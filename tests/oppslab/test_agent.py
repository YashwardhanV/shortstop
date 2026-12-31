"""The dispute agent's fixed steps, with a scripted model."""

from collections.abc import Iterator
from datetime import timedelta
from itertools import count

import pytest
from conftest import empty_tables
from files import collect, draft, on_file, practice, recommend
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.messages import AIMessage
from scripted import Move, ScriptedModel, call, move
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from oppslab.agent import DisputeRun, handle_dispute
from oppslab.files import CannotDrawError
from oppslab.models import Dispute
from oppslab.testdata import Choice, DisputeData, generate, load
from oppslab.tools import DisputeToolbox, RecordRow
from shortstop.config import Settings
from shortstop.investigator import Limits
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
    dispute = practice(data, "refund_made_and_seen_in_the_bank")
    (refund,) = on_file(data, dispute, "refund")
    (bank,) = on_file(data, dispute, "bank")
    proof = [refund.id, bank.id]
    proof += [r.id for r in on_file(data, dispute, "payment_receipt")]
    reference = refund.details["reference"]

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
    dispute = practice(data, "parcel_was_lost")
    (parcel,) = on_file(data, dispute, "delivery")

    result, model = run(desk, dispute, collect(), recommend(Choice.ACCEPT, parcel.id))

    assert (result.choice, result.reply) == (Choice.ACCEPT, None)
    assert model.moves == []


def test_code_lists_what_is_missing(desk: DisputeToolbox, data: DisputeData) -> None:
    dispute = practice(data, "no_login_on_file")
    invoices = [record.id for record in on_file(data, dispute, "invoice")]

    result, model = run(
        desk, dispute, collect(*invoices), recommend(Choice.MORE_PROOF, *invoices)
    )

    assert "authorisation" in result.missing
    assert result.choice == Choice.MORE_PROOF
    # The model is told, and doesn't have to work it out.
    assert "Still missing: authorisation" in model.seen[-1][-1].text


# --- What code overrules ------------------------------------------------------------


def test_it_cannot_fight_while_needed_proof_is_missing(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    dispute = practice(data, "raised_after_the_receipt_rule")
    have = [
        record.id
        for kind in ("delivery", "refund", "bank", "authorisation", "invoice")
        for record in on_file(data, dispute, kind)
    ]

    result, model = run(desk, dispute, collect(*have), recommend(Choice.FIGHT, *have))

    assert result.missing == ["payment_receipt"]
    assert (result.model_choice, result.choice) == (Choice.FIGHT, Choice.MORE_PROOF)
    assert "payment_receipt" in (result.detail or "")
    assert model.moves == []  # So it was never asked for a reply.


@pytest.mark.parametrize(
    ("variant", "because"),
    [
        ("parcel_was_lost", "lost"),
        ("parcel_came_back", "returned"),
        ("no_delivery_scan_yet", "in transit"),
        ("one_order_charged_two_times", "same order"),
        ("paid_from_a_strangers_device", "somebody else"),
        ("second_invoice_is_absent", "invoice"),
    ],
)
def test_it_cannot_fight_against_its_own_records(
    desk: DisputeToolbox, data: DisputeData, variant: str, because: str
) -> None:
    dispute = practice(data, variant)
    everything = [r.id for r in data.records if r.customer_id == dispute.customer_id]

    result, _ = run(
        desk, dispute, collect(*everything), recommend(Choice.FIGHT, *everything)
    )

    assert result.choice == Choice.MORE_PROOF
    assert because in (result.detail or "")


def test_a_small_refund_does_not_prove_the_whole_one(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    dispute = next(
        d
        for n in range(3)
        if on_file(
            data, d := practice(data, "refund_promised_and_never_made", n), "refund"
        )
    )
    everything = [r.id for r in data.records if r.customer_id == dispute.customer_id]

    result, _ = run(
        desk, dispute, collect(*everything), recommend(Choice.FIGHT, *everything)
    )

    assert result.choice == Choice.MORE_PROOF
    assert "full amount" in (result.detail or "")


# --- Facts in the reply -------------------------------------------------------------


@pytest.fixture
def fight(data: DisputeData) -> Dispute:
    return practice(data, "goods_delivered_with_proof")


def reply_with(
    desk: DisputeToolbox,
    data: DisputeData,
    dispute: Dispute,
    *sentences: tuple[str, list[str]],
) -> DisputeRun:
    proof = [r.id for r in data.records if r.customer_id == dispute.customer_id]
    result, _ = run(
        desk,
        dispute,
        collect(*proof),
        recommend(Choice.FIGHT, *proof),
        draft(*sentences),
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
    (parcel,) = on_file(data, fight, "delivery")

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
        "The courier's reference is 5550001234.",
        "It belongs to order_madeUpByTheAI1.",
    ],
)
def test_a_number_or_id_that_the_record_does_not_have_is_rejected(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute, sentence: str
) -> None:
    (parcel,) = on_file(data, fight, "delivery")

    result = reply_with(desk, data, fight, (sentence, [parcel.id]))

    assert_no_reply(result, "not in the records it cites")


def test_true_amounts_and_dates_are_fine_however_they_are_written(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    (parcel,) = on_file(data, fight, "delivery")
    (invoice,) = on_file(data, fight, "invoice")
    rupees = fight.amount_paise // 100
    day = parcel.happened_at + timedelta(hours=5, minutes=30)
    lakh = f"{rupees // 1000},{rupees % 1000:03}" if rupees >= 1000 else str(rupees)

    result = reply_with(
        desk,
        data,
        fight,
        (f"The invoice is for ₹{lakh}.00.", [invoice.id]),
        (f"The parcel arrived on {day.day} {day:%B %Y}.", [parcel.id]),
        (f"It went to {parcel.details['address']}.", [parcel.id]),
    )

    assert result.stop_reason == "decided", result.detail


def test_a_reply_longer_than_razorpay_allows_is_rejected(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    (parcel,) = on_file(data, fight, "delivery")
    long = ("The parcel was delivered to the customer's own address. " * 5, [parcel.id])

    result = reply_with(desk, data, fight, *[long] * 5)

    assert_no_reply(result, "1000")


# --- The deadline -------------------------------------------------------------------


@pytest.mark.parametrize(("seconds", "stopped"), [(-1, False), (0, True), (1, True)])
def test_it_stops_once_the_deadline_has_passed(
    desk: DisputeToolbox, data: DisputeData, seconds: int, stopped: bool
) -> None:
    dispute = practice(data, "parcel_was_lost")
    now = dispute.respond_by + timedelta(seconds=seconds)
    model = ScriptedModel(collect(), recommend(Choice.ACCEPT))

    result = handle_dispute(dispute.id, model, desk, now=now)

    assert (result.stop_reason == "deadline_passed") is stopped
    assert (result.choice is None) is stopped
    # Nothing is spent on a dispute that can't be answered any more.
    assert (len(model.moves) == 2) is stopped


# --- When things go wrong -----------------------------------------------------------


def test_a_dispute_without_a_reason_goes_to_a_person(
    desk: DisputeToolbox, data: DisputeData, engine: Engine
) -> None:
    dispute = practice(data, "parcel_was_lost")
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE oppslab.dispute SET reason = NULL WHERE id = :id"),
            {"id": dispute.id},
        )
    try:
        result, _ = run(desk, dispute)
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE oppslab.dispute SET reason = :r WHERE id = :id"),
                {"r": dispute.reason, "id": dispute.id},
            )

    assert (result.stop_reason, result.choice) == ("no_reason", None)


def test_a_made_up_record_can_not_be_collected(
    desk: DisputeToolbox, data: DisputeData, fight: Dispute
) -> None:
    result, _ = run(desk, fight, collect("rec_invented"))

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
    dispute = practice(data, "parcel_was_lost")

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
    dispute = practice(data, "parcel_was_lost")

    _, model = run(desk, dispute, collect(), recommend(Choice.ACCEPT))

    assert len(set(model.offered)) == 1
    first, second = model.seen
    assert second[: len(first)] == first


def test_the_rule_in_the_prompt_is_the_one_for_its_day(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    old = practice(data, "raised_before_the_receipt_rule")
    new = practice(data, "raised_after_the_receipt_rule")

    _, asked_old = run(desk, old, collect(), recommend(Choice.MORE_PROOF))
    _, asked_new = run(desk, new, collect(), recommend(Choice.MORE_PROOF))

    assert "payment_receipt" not in asked_old.seen[0][1].text
    assert "payment_receipt" in asked_new.seen[0][1].text


def test_an_old_dispute_keeps_its_old_rule_when_it_is_handled_later(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    raised_on_the_last_day = practice(data, "raised_before_the_receipt_rule")
    model = ScriptedModel(collect(), recommend(Choice.MORE_PROOF))

    two_days_later = raised_on_the_last_day.created_at + timedelta(days=2)
    result = handle_dispute(raised_on_the_last_day.id, model, desk, now=two_days_later)

    assert result.missing == []


def test_code_doesnt_give_up_money_when_the_shop_has_all_the_proof(
    desk: DisputeToolbox, data: DisputeData
) -> None:
    """The model may be wrong, or a hidden instruction may have told it to accept."""
    dispute = practice(data, "goods_delivered_with_proof")
    model = ScriptedModel(collect(), recommend(Choice.ACCEPT))

    result = handle_dispute(
        dispute.id, model, desk, now=dispute.created_at + timedelta(hours=1)
    )

    assert (result.model_choice, result.choice) == (Choice.ACCEPT, Choice.MORE_PROOF)
    assert "all the needed proof" in str(result.detail)


@pytest.mark.parametrize(
    "variant", ["parcel_was_lost", "raised_after_the_receipt_rule"]
)
def test_an_acceptance_stands_when_the_records_dont_speak_against_it(
    desk: DisputeToolbox, data: DisputeData, variant: str
) -> None:
    dispute = practice(data, variant)
    model = ScriptedModel(collect(), recommend(Choice.ACCEPT))

    result = handle_dispute(
        dispute.id, model, desk, now=dispute.created_at + timedelta(hours=1)
    )

    assert (result.choice, result.stop_reason) == (Choice.ACCEPT, "decided")


@pytest.mark.parametrize("words", ["It arrived [see note].", "It arrived]."])
def test_a_reply_cannot_bring_its_own_brackets(
    desk: DisputeToolbox, data: DisputeData, words: str
) -> None:
    """Whatever stands in square brackets is read as evidence later on."""
    dispute = practice(data, "goods_delivered_with_proof")
    (parcel,) = on_file(data, dispute, "delivery")

    result, _ = run(
        desk,
        dispute,
        collect(parcel.id),
        recommend(Choice.FIGHT, parcel.id),
        draft((words, [parcel.id])),
    )

    assert (result.stop_reason, result.reply) == ("reply_rejected", None)
    assert "brackets" in str(result.detail)


def test_evidence_that_cannot_be_turned_into_a_file_stops_the_reply(
    desk: DisputeToolbox, data: DisputeData, monkeypatch: pytest.MonkeyPatch
) -> None:
    dispute = practice(data, "goods_delivered_with_proof")
    (parcel,) = on_file(data, dispute, "delivery")

    def cannot(record: RecordRow) -> bytes:
        raise CannotDrawError(f"{record.id} has characters that can't be drawn")

    monkeypatch.setattr("oppslab.agent.draw", cannot)
    result, _ = run(
        desk,
        dispute,
        collect(parcel.id),
        recommend(Choice.FIGHT, parcel.id),
        draft(("The parcel arrived.", [parcel.id])),
    )

    assert (result.stop_reason, result.reply) == ("reply_rejected", None)
    assert parcel.id in str(result.detail)
