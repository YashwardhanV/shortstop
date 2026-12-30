"""A draft may only say what its cited records say."""

import pytest
from sqlalchemy.orm import Session
from worlds import file_for, new_start

from oppslab.casefile import CaseFile
from oppslab.draft import MAX_LENGTH, Draft, Sentence, find_problems
from oppslab.models import CourierEvent
from oppslab.rulebook import IST, Reason
from oppslab.testdata.generator import World


@pytest.fixture
def file(session: Session) -> CaseFile:
    world = World(seed=7)
    start = new_start(world)
    bought = world.buy(start.shopper, start.placed_at, "UPI")
    bought.order.amount_paise = bought.payment.amount_paise = 1_249_900
    bought.order.pincode = "411013"
    world.deliver(bought.order)
    return file_for(session, world, bought.payment, Reason.GOODS_NOT_RECEIVED)


@pytest.fixture
def delivery(file: CaseFile) -> CourierEvent:
    return file.events("TO_CUSTOMER")[-1]


def problems(file: CaseFile, text: str, *evidence: str) -> list[str]:
    draft = Draft(sentences=(Sentence(text=text, evidence_ids=evidence),))
    return find_problems(draft, file)


def day(event: CourierEvent) -> str:
    when = event.created_at.astimezone(IST)
    return f"{when.day} {when:%B %Y}"


# --- Citations ----------------------------------------------------------------------


def test_a_sentence_backed_by_its_record_is_fine(
    file: CaseFile, delivery: CourierEvent
) -> None:
    text = f"The parcel was delivered to pincode 411013 on {day(delivery)}."

    assert problems(file, text, delivery.id) == []


def test_a_sentence_without_evidence_is_refused(file: CaseFile) -> None:
    (problem,) = problems(file, "The customer signed for the parcel.")

    assert "no evidence" in problem


def test_an_invented_evidence_id_is_refused(file: CaseFile) -> None:
    (problem,) = problems(file, "The parcel arrived.", "scan_madeup00000001")

    assert "scan_madeup00000001 is not in this case" in problem


def test_one_real_id_does_not_excuse_an_invented_one(
    file: CaseFile, delivery: CourierEvent
) -> None:
    assert problems(file, "The parcel arrived.", delivery.id, "scan_madeup00000001")


def test_a_second_sentence_cannot_hide_behind_the_first(
    file: CaseFile, delivery: CourierEvent
) -> None:
    text = "The parcel arrived. the customer then thanked us."

    assert any("more than one sentence" in p for p in problems(file, text, delivery.id))


def test_an_empty_draft_is_refused(file: CaseFile) -> None:
    assert find_problems(Draft(sentences=()), file) == ["the draft is empty"]


def test_blank_text_is_refused(file: CaseFile, delivery: CourierEvent) -> None:
    assert problems(file, "  ", delivery.id)


# --- Numbers must match the cited record --------------------------------------------


@pytest.mark.parametrize("amount", ["₹12,499", "₹12,499.00", "Rs. 12499", "INR 12,499"])
def test_the_right_amount_is_fine_however_it_is_written(
    file: CaseFile, amount: str
) -> None:
    assert problems(file, f"The order cost {amount}.", file.order.id) == []


@pytest.mark.parametrize("amount", ["₹12,500", "₹12,499.01", "₹1,24,990", "₹1249900"])
def test_a_wrong_amount_is_refused(file: CaseFile, amount: str) -> None:
    (problem,) = problems(file, f"The order cost {amount}.", file.order.id)

    assert amount in problem


def test_a_wrong_date_is_refused(file: CaseFile, delivery: CourierEvent) -> None:
    (problem,) = problems(file, "It was delivered on 1 January 2026.", delivery.id)

    assert "1 January 2026" in problem


def test_a_date_that_does_not_exist_is_refused(
    file: CaseFile, delivery: CourierEvent
) -> None:
    assert problems(file, "It was delivered on 31 November 2026.", delivery.id)


def test_a_true_number_from_another_record_is_refused(
    file: CaseFile, delivery: CourierEvent
) -> None:
    """The amount is right, but a courier scan can't prove it."""
    assert problems(file, "The order cost ₹12,499.", delivery.id)


def test_part_of_a_longer_number_does_not_count(
    file: CaseFile, delivery: CourierEvent
) -> None:
    (problem,) = problems(file, "It went to pincode 4110.", delivery.id)

    assert "4110" in problem


def test_an_id_in_the_text_must_belong_to_the_evidence(
    file: CaseFile, delivery: CourierEvent
) -> None:
    text = f"Payment {file.payment.id} was captured."

    assert problems(file, text, file.payment.id) == []
    assert problems(file, text, delivery.id)


def test_digits_inside_a_record_id_do_not_count(
    file: CaseFile, delivery: CourierEvent
) -> None:
    """Otherwise an invented number could pass because an ID happens to hold it."""
    delivery.shipment_id = "ship_abc777xyz00000"

    (problem,) = problems(file, "The courier called 777 times.", delivery.id)

    assert "777" in problem


# --- Length -------------------------------------------------------------------------


def test_a_draft_longer_than_razorpay_accepts_is_refused(
    file: CaseFile, delivery: CourierEvent
) -> None:
    fits = Sentence(text="a" * MAX_LENGTH, evidence_ids=(delivery.id,))
    too_long = Sentence(text="a" * (MAX_LENGTH + 1), evidence_ids=(delivery.id,))

    assert find_problems(Draft(sentences=(fits,)), file) == []
    (problem,) = find_problems(Draft(sentences=(too_long,)), file)
    assert "1001 characters" in problem
