"""Cases where a careless rule would be sure of the wrong answer.

The 100 invented cases contain none of these, so each one is built by hand.
"""

from datetime import timedelta

import pytest
from dispute_worlds import file_for, new_start

from oppslab.proof import find_proof
from oppslab.records import Authorisation, Payment
from oppslab.rulebook import Choice, Proof, Reason
from oppslab.rules import recommend, speaks_against
from oppslab.testdata.recipes import charged_again, returned_in_time, second_order
from oppslab.testdata.words import LIKES_IT
from oppslab.testdata.world import Parcel, Purchase, Start, World

FIGHT, ACCEPT, MORE_PROOF = Choice


@pytest.fixture
def world() -> World:
    return World(seed=7)


@pytest.fixture
def start(world: World) -> Start:
    return new_start(world, "RuPay")


@pytest.fixture
def bought(world: World, start: Start) -> Purchase:
    return world.buy(start.shopper, start.placed_at, start.network)


def answer(world: World, payment: Payment, reason: Reason) -> Choice | None:
    found = recommend(file_for(world, payment, reason), reason)
    return found.choice if found else None


# --- "It never arrived" -------------------------------------------------------------


def test_an_order_that_never_shipped_is_not_called_delivered(
    world: World, bought: Purchase
) -> None:
    assert answer(world, bought.payment, Reason.GOODS_NOT_RECEIVED) is None


def test_a_parcel_sent_back_after_a_signature_is_not_a_delivery(
    world: World, bought: Purchase
) -> None:
    delivery = world.deliver(bought.order)
    parcel = Parcel(
        delivery.parcel_id,
        bought.order,
        "TO_CUSTOMER",
        delivery.courier,
        delivery.tracking_number,
    )
    world.scan(
        parcel,
        "RETURNED_TO_SENDER",
        "560001",
        delivery.happened_at + timedelta(days=2),
        "Refused by the neighbour who signed",
    )

    assert answer(world, bought.payment, Reason.GOODS_NOT_RECEIVED) == ACCEPT


def test_a_message_after_the_last_scan_is_left_for_a_reader(
    world: World, bought: Purchase
) -> None:
    """The courier's scans stop at the van, but the customer may say it came."""
    world.send_out(bought.order)
    world.say(bought.order, 8, "CUSTOMER", LIKES_IT)

    assert answer(world, bought.payment, Reason.GOODS_NOT_RECEIVED) is None


# --- "I never got my refund" --------------------------------------------------------


def test_two_part_refunds_add_up(world: World, start: Start) -> None:
    payment = returned_in_time(world, start).bought.payment
    half = payment.amount_paise // 2
    for amount in (half, payment.amount_paise - half):
        world.bank_line(world.refund(payment, day=14, amount=amount))

    assert answer(world, payment, Reason.REFUND_NOT_PROCESSED) == FIGHT


def test_a_refund_for_another_order_proves_nothing(world: World, start: Start) -> None:
    payment = returned_in_time(world, start).bought.payment
    earlier = min(world.of(Payment), key=lambda p: p.happened_at)
    world.bank_line(world.refund(earlier, day=14))

    assert answer(world, payment, Reason.REFUND_NOT_PROCESSED) == ACCEPT


def test_no_return_and_no_refund_is_left_for_a_reader(
    world: World, bought: Purchase
) -> None:
    """Whether money is owed depends on what was promised in the chat."""
    world.deliver(bought.order)

    assert answer(world, bought.payment, Reason.REFUND_NOT_PROCESSED) is None


def test_a_return_still_on_its_way_is_not_yet_owed(
    world: World, bought: Purchase
) -> None:
    world.deliver(bought.order)
    world.ship(bought.order, day=9, back=True)

    assert answer(world, bought.payment, Reason.REFUND_NOT_PROCESSED) is None


# --- "I was charged twice" ----------------------------------------------------------


def test_refunding_the_first_charge_also_settles_the_second(
    world: World, start: Start
) -> None:
    """The customer disputes one charge, but the shop gave back the other."""
    bought, extra = charged_again(world, start)
    world.bank_line(world.refund(bought.payment, day=8))

    assert answer(world, extra, Reason.CHARGED_TWICE) == FIGHT


def test_a_single_charge_is_left_for_a_reader(world: World, bought: Purchase) -> None:
    """The other payment may have been cash, which no record here shows."""
    world.deliver(bought.order)

    assert answer(world, bought.payment, Reason.CHARGED_TWICE) is None


def test_three_charges_are_left_for_a_reader(world: World, start: Start) -> None:
    bought, extra = charged_again(world, start)
    world.pay(bought.order, start.network, wait=900)

    assert answer(world, extra, Reason.CHARGED_TWICE) is None


def test_a_second_order_that_never_shipped_is_left_for_a_reader(
    world: World, start: Start
) -> None:
    """It has an invoice and a log, but nothing shows that it was a real purchase."""
    _, payment, _ = second_order(world, start, shipped=False)
    world.invoice(payment)

    assert answer(world, payment, Reason.CHARGED_TWICE) is None


def test_two_invoices_on_one_order_are_left_for_a_reader(
    world: World, start: Start
) -> None:
    """Two pieces, or one piece billed twice."""
    _, extra = charged_again(world, start)
    world.invoice(extra)

    assert answer(world, extra, Reason.CHARGED_TWICE) is None


# --- "That wasn't me" ---------------------------------------------------------------


def test_a_new_phone_with_a_correct_code_is_left_for_a_reader(
    world: World, bought: Purchase
) -> None:
    """People do buy new phones."""
    bought.log.device_id = "device_brandnew000001"
    world.deliver(bought.order)

    assert answer(world, bought.payment, Reason.NOT_RECOGNISED) is None


def test_the_usual_phone_without_a_code_is_left_for_a_reader(
    world: World, bought: Purchase
) -> None:
    bought.log.factor = "NONE"
    world.deliver(bought.order)

    assert answer(world, bought.payment, Reason.NOT_RECOGNISED) is None


def test_the_usual_phone_but_a_new_address_is_left_for_a_reader(
    world: World, bought: Purchase
) -> None:
    """A gift, or a stolen phone."""
    bought.order.pincode = "110001"
    world.deliver(bought.order)

    assert answer(world, bought.payment, Reason.NOT_RECOGNISED) is None


def test_two_logs_for_one_payment_are_left_for_a_reader(
    world: World, bought: Purchase
) -> None:
    world.log(bought.payment, device_id="device_x", city="Pune", result="DECLINED")
    world.deliver(bought.order)

    assert answer(world, bought.payment, Reason.NOT_RECOGNISED) is None


# --- What the check on the model's advice relies on ---------------------------------


def test_a_signature_in_another_pincode_speaks_against_a_fight(
    world: World, bought: Purchase
) -> None:
    world.deliver(bought.order, pincode="110001")

    file = file_for(world, bought.payment, Reason.GOODS_NOT_RECEIVED)

    assert "another pincode" in str(speaks_against(file, Reason.GOODS_NOT_RECEIVED))


def test_a_phone_used_only_once_before_is_not_the_usual_one(
    world: World, start: Start, bought: Purchase
) -> None:
    world.deliver(bought.order)
    first = min(world.of(Authorisation), key=lambda log: log.happened_at)
    first.device_id = "device_another00001"

    file = file_for(world, bought.payment, Reason.NOT_RECOGNISED)

    assert "phone" in str(speaks_against(file, Reason.NOT_RECOGNISED))


def test_a_refund_that_failed_is_no_refund(world: World, start: Start) -> None:
    payment = returned_in_time(world, start).bought.payment
    world.refund(payment, day=14, failed=True)

    file = file_for(world, payment, Reason.REFUND_NOT_PROCESSED)

    assert not find_proof(file, Reason.REFUND_NOT_PROCESSED, Proof.REFUND_RECORD)
    assert "no refund" in str(speaks_against(file, Reason.REFUND_NOT_PROCESSED))
