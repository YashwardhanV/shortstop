"""The dispute agent's fixed steps, with a scripted model."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from conftest import empty_tables
from files import (
    answer_to,
    case_of,
    collect,
    draft,
    on_file,
    practice,
    recommend,
    words_behind,
)
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.messages import AIMessage
from scripted import Move, ScriptedModel, call, move
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from oppslab.agent import DisputeRun, handle_dispute
from oppslab.files import CannotDrawError
from oppslab.models import Dispute
from oppslab.records import Saved
from oppslab.rulebook import Choice
from oppslab.testdata import DisputeData, generate, load
from oppslab.tools import DisputeToolbox
from shortstop.config import Settings
from shortstop.investigator import Limits
from shortstop.money import in_rupees
from shortstop.tools import open_toolbox

HOUR = timedelta(hours=1)


@pytest.fixture(scope="module")
def data(engine: Engine) -> Iterator[DisputeData]:
    data = generate()
    with Session(engine) as session, session.begin():
        load(session, data)
    yield data
    empty_tables(engine)


@pytest.fixture
def desk(agent_settings: Settings, data: DisputeData) -> Iterator[DisputeToolbox]:
    with open_toolbox(agent_settings) as tools:
        yield DisputeToolbox(tools.connection)


def run(
    desk: DisputeToolbox, dispute: Dispute, *moves: Move, **options: object
) -> tuple[DisputeRun, ScriptedModel]:
    model = ScriptedModel(*moves)
    now = dispute.created_at + HOUR
    return handle_dispute(dispute.id, model, desk, now=now, **options), model  # type: ignore[arg-type]


# --- The normal ways ----------------------------------------------------------------


def test_a_dispute_to_fight_ends_with_a_cited_reply(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    dispute = practice(data, "refund_on_the_statement")
    (refund,) = on_file(data, dispute, "refund")
    (bank,) = on_file(data, dispute, "bank")
    proof = [refund.id, bank.id]
    reference = refund.details["bank_reference"]

    result, _ = run(
        desk,
        dispute,
        collect(*proof),
        recommend(Choice.FIGHT, *proof),
        draft(
            (f"We refunded the payment under reference {reference}.", [refund.id]),
            ("The same reference left our bank account.", [bank.id]),
        ),
    )

    assert (result.choice, result.stop_reason) == (Choice.FIGHT, "decided")
    assert result.missing == []
    assert result.reply is not None
    assert f"reference {reference}. [{refund.id}]" in result.reply
    assert len(result.reply) <= 1000


def test_accepting_needs_no_reply(desk: DisputeToolbox, data: DisputeData) -> None:
    dispute = practice(data, "parcel_lost")
    *_, parcel = on_file(data, dispute, "delivery")

    result, model = run(desk, dispute, collect(), recommend(Choice.ACCEPT, parcel.id))

    assert (result.choice, result.reply) == (Choice.ACCEPT, None)
    assert model.moves == []


def test_code_lists_what_is_missing(desk: DisputeToolbox, data: DisputeData) -> None:
    dispute = practice(data, "bare_scan_and_a_denial")

    result, model = run(desk, dispute, collect(), recommend(Choice.MORE_PROOF))

    assert result.missing == ["DELIVERY_PROOF"]
    assert result.choice == Choice.MORE_PROOF
    # The model is told, and doesn't have to work it out.
    assert "not on file: DELIVERY_PROOF" in model.seen[-1][-1].text


@pytest.mark.parametrize(
    "variant",
    sorted(a.variant for a in generate().answers if a.split == "practice"),
)
def test_a_model_that_reads_well_gets_every_practice_dispute_right(
    desk: DisputeToolbox, data: DisputeData, variant: str
) -> None:
    dispute = practice(data, variant)
    answer = answer_to(data, dispute)
    words = words_behind(case_of(data, dispute), answer.choice, answer.evidence_ids)
    advice = recommend(Choice(answer.choice), *answer.evidence_ids, explained_by=words)

    result, _ = run(
        desk,
        dispute,
        collect(*answer.evidence_ids),
        advice,
        draft(("The records show it.", answer.evidence_ids[:1])),
    )

    assert (result.choice, result.stop_reason) == (answer.choice, "decided")
    assert result.explained_by == words


def test_the_model_reads_rupees_and_indian_dates_and_never_paise(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    dispute = practice(data, "refund_on_the_statement")

    _, model = run(desk, dispute, collect(), recommend(Choice.MORE_PROOF))

    shown = model.seen[0][1].text
    assert in_rupees(dispute.amount_paise) in shown
    assert "paise" not in shown
    assert str(dispute.amount_paise) not in shown


# --- What code overrules ------------------------------------------------------------


@pytest.mark.parametrize(
    ("variant", "because"),
    [
        ("parcel_lost", "lost"),
        ("bare_scan_and_a_denial", "nobody signed"),
        ("refund_never_sent", "no refund of the full amount"),
        ("one_order_two_charges", "same order"),
        ("second_invoice_not_found", "no invoice"),
        ("no_second_factor", "without an approved PIN"),
        ("phone_was_stolen", "address"),
    ],
)
def test_it_cannot_fight_against_the_records_without_the_customers_words(
    desk: DisputeToolbox, data: DisputeData, variant: str, because: str
) -> None:
    dispute = practice(data, variant)

    stubborn = recommend(Choice.FIGHT)
    result, model = run(desk, dispute, collect(), stubborn, stubborn)

    assert (result.model_choice, result.choice) == (Choice.FIGHT, Choice.MORE_PROOF)
    assert because in (result.detail or "")
    assert model.moves == []  # So it was never asked for a reply.


def test_a_couriers_note_is_no_reason_to_fight(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    dispute = practice(data, "parcel_lost")
    *_, last = on_file(data, dispute, "delivery")

    result, _ = run(
        desk,
        dispute,
        collect(last.id),
        recommend(Choice.FIGHT, last.id, explained_by=last.id),
        recommend(Choice.FIGHT, last.id, explained_by=last.id),
    )

    assert result.choice == Choice.MORE_PROOF


def test_made_up_words_explain_nothing(desk: DisputeToolbox, data: DisputeData) -> None:
    dispute = practice(data, "parcel_lost")
    made_up = recommend(Choice.FIGHT, explained_by="msg_invented")

    result, _ = run(desk, dispute, collect(), made_up, made_up)

    assert (result.stop_reason, result.choice) == ("rejected", None)
    assert "msg_invented" in (result.detail or "")


# --- Facts in the reply -------------------------------------------------------------


@pytest.fixture
def fight(data: DisputeData) -> Dispute:
    return practice(data, "handed_over_with_proof")


def reply_with(
    desk: DisputeToolbox,
    data: DisputeData,
    dispute: Dispute,
    *sentences: tuple[str, list[str]],
) -> DisputeRun:
    proof = [r.id for r in on_file(data, dispute, "delivery")]
    result, _ = run(
        desk,
        dispute,
        collect(*proof),
        recommend(Choice.FIGHT, *proof),
        draft(*sentences),
        draft(*sentences),  # It gets a second try, and says the same again.
    )
    return result


def assert_no_reply(result: DisputeRun, because: str) -> None:
    """The advice stands, but a person has to write the reply."""
    assert (result.choice, result.stop_reason) == (Choice.FIGHT, "reply_rejected")
    assert result.reply is None
    assert because in (result.detail or "")


def test_a_fact_without_evidence_is_rejected(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    *_, parcel = on_file(data, fight, "delivery")

    result = reply_with(
        desk,
        data,
        fight,
        ("The parcel was delivered.", [parcel.id]),
        ("The customer is known for doing this.", []),
    )

    assert_no_reply(result, "without evidence")


def test_an_invented_evidence_id_is_rejected(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    result = reply_with(desk, data, fight, ("It was delivered.", ["rec_invented"]))

    assert_no_reply(result, "rec_invented")


def test_another_customers_record_is_rejected(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    other = next(r for r in data.records if r.customer_id != fight.customer_id)

    result = reply_with(desk, data, fight, ("It was delivered.", [other.id]))

    assert_no_reply(result, other.id)


@pytest.mark.parametrize(
    "sentence",
    [
        "It was delivered on 31 February 2019.",
        "The customer paid ₹99,99,999.00.",
        "The courier's reference is 555000123499.",
        "It belongs to order_madeUpByTheAI1.",
    ],
)
def test_a_number_or_id_that_the_record_does_not_have_is_rejected(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute, sentence: str
) -> None:
    *_, parcel = on_file(data, fight, "delivery")

    result = reply_with(desk, data, fight, (sentence, [parcel.id]))

    assert_no_reply(result, "not in the records it cites")


def test_true_amounts_and_dates_are_fine_however_they_are_written(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    *_, parcel = on_file(data, fight, "delivery")
    invoice = next(
        i
        for i in on_file(data, fight, "invoice")
        if i.details["payment_id"] == fight.payment_id
    )
    order = next(
        o for o in on_file(data, fight, "order") if o.id == invoice.details["order_id"]
    )
    rupees = fight.amount_paise // 100
    day = parcel.happened_at + timedelta(hours=5, minutes=30)
    lakh = f"{rupees // 1000},{rupees % 1000:03}" if rupees >= 1000 else str(rupees)

    result = reply_with(
        desk,
        data,
        fight,
        (f"The invoice is for ₹{lakh}.00.", [invoice.id]),
        (f"The parcel arrived on {day.day} {day:%B %Y}.", [parcel.id]),
        (f"It went to {order.details['address']}.", [order.id]),
    )

    assert result.stop_reason == "decided", result.detail


def test_a_reply_longer_than_razorpay_allows_is_rejected(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    *_, parcel = on_file(data, fight, "delivery")
    long = ("The parcel was delivered to the customer's own address. " * 5, [parcel.id])

    result = reply_with(desk, data, fight, *[long] * 5)

    assert_no_reply(result, "1000")


# --- The deadline -------------------------------------------------------------------


@pytest.mark.parametrize(("seconds", "stopped"), [(-1, False), (0, True), (1, True)])
def test_it_stops_once_the_deadline_has_passed(
    desk: DisputeToolbox, data: DisputeData, seconds: int, stopped: bool
) -> None:
    dispute = practice(data, "parcel_lost")
    now = dispute.respond_by + timedelta(seconds=seconds)
    model = ScriptedModel(collect(), recommend(Choice.ACCEPT))

    result = handle_dispute(dispute.id, model, desk, now=now)

    assert (result.stop_reason == "deadline_passed") is stopped
    assert (result.choice is None) is stopped
    # Nothing is spent on a dispute that can't be answered any more.
    assert (len(model.moves) == 2) is stopped


# --- When things go wrong -----------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "stop_reason", "because"),
    [
        ("gateway_code = NULL", "no_rule", "no network code"),
        ("gateway_code = '9999'", "no_rule", "no rule for"),
        ("customer_id = NULL", "no_records", "no record of payment"),
        ("customer_id = 'cust_unknown'", "no_records", "on file"),
        ("status = 'under_review'", "not_open", "under_review"),
    ],
)
def test_a_dispute_it_cannot_deal_with_goes_to_a_person(
    desk: DisputeToolbox,
    data: DisputeData,
    engine: Engine,
    change: str,
    stop_reason: str,
    because: str,
) -> None:
    dispute = practice(data, "parcel_lost")
    before = {
        "id": dispute.id,
        "code": dispute.gateway_code,
        "customer": dispute.customer_id,
    }
    with engine.begin() as connection:
        connection.execute(
            text(f"UPDATE oppslab.dispute SET {change} WHERE id = :id"), before
        )
    try:
        result, model = run(desk, dispute)
    finally:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE oppslab.dispute SET gateway_code = :code, status = 'open', "
                    "customer_id = :customer WHERE id = :id"
                ),
                before,
            )

    assert (result.stop_reason, result.choice) == (stop_reason, None)
    assert because in (result.detail or "")
    assert model.seen == []


def test_a_file_too_long_to_read_whole_is_not_read_in_part(
    desk: DisputeToolbox, data: DisputeData, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DisputeToolbox, "max_rows", 10)

    result, model = run(desk, practice(data, "parcel_lost"))

    assert (result.stop_reason, model.seen) == ("no_records", [])
    assert "too many to read" in (result.detail or "")


def test_a_made_up_record_can_not_be_collected(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    made_up = collect("rec_invented")
    result, _ = run(desk, fight, made_up, made_up)

    assert (result.stop_reason, result.choice) == ("rejected", None)
    assert "rec_invented" in (result.detail or "")


@pytest.mark.parametrize(
    "bad",
    [
        AIMessage("I think we should fight."),
        move(call("Recommend", choice="FIGHT", why="x", evidence_ids=[])),
        move(call("CollectProof", evidence_ids="all of them")),
    ],
)
def test_the_wrong_kind_of_answer_gets_one_reminder(
    desk: DisputeToolbox, data: DisputeData, bad: AIMessage
) -> None:
    dispute = practice(data, "parcel_lost")

    helped, _ = run(desk, dispute, bad, collect(), recommend(Choice.ACCEPT))
    stuck, _ = run(desk, dispute, bad, bad)

    assert helped.choice == Choice.ACCEPT
    assert (stuck.stop_reason, stuck.choice) == ("no_answer", None)


def test_a_busy_service_gives_no_advice(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    result, _ = run(desk, fight, ModelRateLimitError("busy"))

    assert (result.stop_reason, result.detail) == ("model_error", "ModelRateLimitError")


def test_it_keeps_to_its_limits(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    ticks = count(0, 30)
    late, _ = run(desk, fight, collect(), collect(), clock=lambda: next(ticks))
    dear, _ = run(desk, fight, collect(), limits=Limits(cost_microusd=1))

    assert late.stop_reason == "out_of_time"
    assert dear.stop_reason == "out_of_budget"


def test_the_conversation_only_grows_and_the_tools_stay_the_same(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    dispute = practice(data, "parcel_lost")

    _, model = run(desk, dispute, collect(), recommend(Choice.ACCEPT))

    assert len(set(model.offered)) == 1
    first, second = model.seen
    assert second[: len(first)] == first


def test_an_old_dispute_keeps_its_old_rule_when_it_is_handled_later(
    desk: DisputeToolbox, data: DisputeData, engine: Engine
) -> None:
    """UPI code 1084 has no rule from 25 November 2026, but this one came before."""
    dispute = practice(data, "two_real_orders")
    raised = datetime(2026, 11, 24, 15, tzinfo=UTC)
    before = {
        "id": dispute.id,
        "network": dispute.network,
        "code": dispute.gateway_code,
        "raised": dispute.created_at,
        "by": dispute.respond_by,
    }
    change = text(
        "UPDATE oppslab.dispute SET network = :network, gateway_code = :code, "
        "created_at = :raised, respond_by = :by WHERE id = :id"
    )
    moved = before | {
        "network": "UPI",
        "code": "1084",
        "raised": raised,
        "by": raised + timedelta(days=9),
    }
    model = ScriptedModel(collect(), recommend(Choice.MORE_PROOF))
    with engine.begin() as connection:
        connection.execute(change, moved)
    try:
        two_days_later = raised + timedelta(days=2)
        result = handle_dispute(dispute.id, model, desk, now=two_days_later)
    finally:
        with engine.begin() as connection:
            connection.execute(change, before)

    assert result.stop_reason == "decided"
    assert "Duplicate Processing" in model.seen[0][1].text


def test_code_doesnt_give_up_money_when_the_shop_has_all_the_proof(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    """The model may be wrong, or a hidden instruction may have told it to accept."""
    dispute = practice(data, "handed_over_with_proof")

    stubborn = recommend(Choice.ACCEPT)
    result, _ = run(desk, dispute, collect(), stubborn, stubborn)

    assert (result.model_choice, result.choice) == (Choice.ACCEPT, Choice.MORE_PROOF)
    assert "prove the shop's side" in str(result.detail)


@pytest.mark.parametrize("words", ["It arrived [see note].", "It arrived]."])
def test_a_reply_cannot_bring_its_own_brackets(
    desk: DisputeToolbox, data: DisputeData, words: str
) -> None:
    """Whatever stands in square brackets is read as evidence later on."""
    dispute = practice(data, "handed_over_with_proof")
    *_, parcel = on_file(data, dispute, "delivery")

    result, _ = run(
        desk,
        dispute,
        collect(parcel.id),
        recommend(Choice.FIGHT, parcel.id),
        draft((words, [parcel.id])),
        draft((words, [parcel.id])),
    )

    assert (result.stop_reason, result.reply) == ("reply_rejected", None)
    assert "brackets" in str(result.detail)


def test_evidence_that_cannot_be_turned_into_a_file_stops_the_reply(
    desk: DisputeToolbox, data: DisputeData, monkeypatch: pytest.MonkeyPatch
) -> None:
    dispute = practice(data, "handed_over_with_proof")
    *_, parcel = on_file(data, dispute, "delivery")

    def cannot(record: Saved) -> bytes:
        raise CannotDrawError(f"{record.id} has characters that can't be drawn")

    monkeypatch.setattr("oppslab.agent.draw", cannot)
    result, _ = run(
        desk,
        dispute,
        collect(parcel.id),
        recommend(Choice.FIGHT, parcel.id),
        draft(("The parcel arrived.", [parcel.id])),
        draft(("The parcel arrived.", [parcel.id])),
    )

    assert (result.stop_reason, result.reply) == ("reply_rejected", None)
    assert parcel.id in str(result.detail)


def test_a_model_that_waits_for_its_turn_brings_its_own_clock(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    """Otherwise a free key's limits would use up the agent's time."""

    class Waits(ScriptedModel):
        def clock(self) -> float:
            return 1_000.0

    dispute = practice(data, "parcel_lost")
    model = Waits(collect(), recommend(Choice.ACCEPT))

    result = handle_dispute(dispute.id, model, desk, now=dispute.created_at + HOUR)

    assert (result.stop_reason, result.duration_ms) == ("decided", 0)


# --- One second try, which the first real runs showed to be needed ------------------


def test_naming_the_dispute_as_evidence_does_no_harm(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    """Claude did this in 17 of its first 30, and lost every answer over it."""
    dispute = practice(data, "parcel_lost")
    *_, parcel = on_file(data, dispute, "delivery")

    result, model = run(
        desk,
        dispute,
        collect(dispute.id, parcel.id),
        recommend(Choice.ACCEPT, dispute.id, parcel.id),
    )

    assert (result.choice, result.stop_reason) == (Choice.ACCEPT, "decided")
    assert result.evidence_ids == [parcel.id]
    assert len(model.seen) == 2


def test_a_wrong_id_goes_back_once_with_the_reason(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    dispute = practice(data, "parcel_lost")

    result, model = run(
        desk, dispute, collect("rec_typo"), collect(), recommend(Choice.ACCEPT)
    )

    assert result.choice == Choice.ACCEPT
    assert "rec_typo" in model.seen[1][-1].text


def test_advice_that_forgot_to_name_the_words_can_be_completed(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    dispute = practice(data, "customer_said_it_came")
    *_, said = [
        m for m in on_file(data, dispute, "chat") if "SHOP" not in str(m.details)
    ]
    *_, parcel = on_file(data, dispute, "delivery")

    result, model = run(
        desk,
        dispute,
        collect(said.id),
        recommend(Choice.FIGHT, said.id),
        recommend(Choice.FIGHT, said.id, explained_by=said.id),
        draft(("The parcel was delivered.", [parcel.id])),
    )

    assert (result.choice, result.stop_reason) == (Choice.FIGHT, "decided")
    assert "nothing that the customer wrote" in model.seen[2][-1].text


@pytest.mark.parametrize(
    ("variant", "told"),
    [
        ("customer_said_it_came", "nobody signed or gave a code"),
        ("handed_over_with_proof", "alone prove the shop's side"),
    ],
)
def test_the_model_is_told_what_the_records_alone_show(
    desk: DisputeToolbox, data: DisputeData, variant: str, told: str
) -> None:
    dispute = practice(data, variant)

    _, model = run(desk, dispute, collect(), recommend(Choice.MORE_PROOF))

    assert told in model.seen[1][-1].text


def test_a_reply_can_be_put_right_once(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    *_, parcel = on_file(data, fight, "delivery")

    result, model = run(
        desk,
        fight,
        collect(parcel.id),
        recommend(Choice.FIGHT, parcel.id),
        draft(("It arrived on 31 February 2019.", [parcel.id])),
        draft(("The parcel arrived.", [parcel.id])),
    )

    assert result.reply is not None and "February" not in result.reply
    assert "31" in model.seen[3][-1].text
