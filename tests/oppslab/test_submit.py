"""From advice to Razorpay: the guard, a draft, a person, and then the answer."""

import json
from collections.abc import Iterator
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from conftest import empty_tables
from files import on_file, practice
from pydantic import SecretStr
from shop import Shop
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from oppslab.files import CannotDrawError, draw
from oppslab.models import Dispute, DisputeRunRecord, ProofFile
from oppslab.propose import propose_answer
from oppslab.submit import run_once
from oppslab.testdata import DisputeData, generate, load
from oppslab.tools import RecordRow
from shortstop.app.live import LiveStore
from shortstop.app.worklist import Group, worklist
from shortstop.approvals import approve, code_for, review
from shortstop.causes import Action
from shortstop.executor import NotReady
from shortstop.executor import run_once as run_refunds
from shortstop.executor import send as send_refund
from shortstop.fake_razorpay import (
    FAKE_KEY,
    FAKE_SECRET,
    Crash,
    FakeRazorpay,
    Fault,
    as_razorpay,
)
from shortstop.guard import Decision, Outcome, Rule, decide, set_switch
from shortstop.models import AuditEvent, Proposal
from shortstop.progress import State, state_of
from shortstop.razorpay import (
    ExecutorSettings,
    KeyRefusedError,
    Razorpay,
    RefusedError,
)

EVERYTHING = generate()


@pytest.fixture(autouse=True)
def disputes(engine: Engine) -> Iterator[DisputeData]:
    with Session(engine) as session, session.begin():
        load(session, DATA)
    yield DATA
    empty_tables(engine)


@pytest.fixture
def fake() -> FakeRazorpay:
    fake = FakeRazorpay({})
    fake.disputes = [as_razorpay(dispute) for dispute in DATA.disputes]
    return fake


@pytest.fixture
def razorpay(fake: FakeRazorpay) -> Razorpay:
    settings = ExecutorSettings(
        razorpay_key_id=FAKE_KEY, razorpay_key_secret=SecretStr(FAKE_SECRET)
    )
    return Razorpay(settings, transport=fake.transport())


FIGHT = practice(EVERYTHING, "refund_on_the_statement")
ACCEPT = practice(EVERYTHING, "refund_never_sent")
OTHER = practice(EVERYTHING, "parcel_lost")
# Only these three, because every test loads them afresh.
MINE = {FIGHT.id, ACCEPT.id, OTHER.id}
CUSTOMERS = {FIGHT.customer_id, ACCEPT.customer_id, OTHER.customer_id, None}
DATA = DisputeData(
    disputes=[d for d in EVERYTHING.disputes if d.id in MINE],
    records=[r for r in EVERYTHING.records if r.customer_id in CUSTOMERS],
    answers=[],
)
NOW = {d.id: d.created_at + timedelta(hours=1) for d in (FIGHT, ACCEPT, OTHER)}


def advised(engine: Engine, dispute: Dispute, choice: str | None) -> UUID:
    """A finished run of the agent that ended with this advice."""
    reply = None
    if choice == "FIGHT":
        (refund,) = on_file(DATA, dispute, "refund")
        reply = f"It was refunded. [{refund.id}]"
    run_id = uuid4()
    with Session(engine) as session, session.begin():
        session.add(
            DisputeRunRecord(
                id=run_id,
                dispute_id=dispute.id,
                model="scripted",
                prompt_version="1",
                rulebook_version="1",
                choice=choice,
                model_choice=choice,
                stop_reason="decided",
                detail=None,
                why="Because.",
                explained_by=None,
                evidence_ids=[],
                missing=[],
                reply=reply,
                input_tokens=0,
                output_tokens=0,
                cost_microusd=0,
                duration_ms=0,
                steps=[],
            )
        )
    return run_id


def proposed(engine: Engine, dispute: Dispute, choice: str) -> UUID:
    run_id = advised(engine, dispute, choice)
    with Session(engine) as session, session.begin():
        proposal_id = propose_answer(session, run_id)
    assert proposal_id is not None
    return proposal_id


def ask_guard(engine: Engine, proposal_id: UUID, dispute: Dispute) -> Decision:
    return decide(engine, proposal_id, now=lambda: NOW[dispute.id])


def approve_it(engine: Engine, proposal_id: UUID, dispute: Dispute) -> None:
    with Session(engine) as session:
        code = code_for(session.get_one(Proposal, proposal_id))
    approve(engine, proposal_id, code, by="asha", at=NOW[dispute.id])


def ready(engine: Engine, dispute: Dispute, choice: str) -> UUID:
    proposal_id = proposed(engine, dispute, choice)
    assert ask_guard(engine, proposal_id, dispute).outcome == Outcome.HOLD
    return proposal_id


def state(engine: Engine, proposal_id: UUID) -> State:
    with Session(engine) as session:
        return state_of(session, proposal_id)


def at_razorpay(fake: FakeRazorpay, dispute: Dispute) -> dict[str, object]:
    return next(item for item in fake.disputes if item["id"] == dispute.id)


# --- What is proposed ---------------------------------------------------------------


def test_a_fight_is_proposed_with_its_exact_words_and_files(engine: Engine) -> None:
    proposal_id = proposed(engine, FIGHT, "FIGHT")

    (refund,) = on_file(DATA, FIGHT, "refund")
    with Session(engine) as session:
        proposal = session.get_one(Proposal, proposal_id)
        content = json.loads(proposal.content or "")
        file = session.get_one(ProofFile, content["files"][0]["sha256"])
    assert (proposal.action, proposal.destination) == (Action.SUBMIT_REPLY, None)
    assert proposal.amount_paise == FIGHT.amount_paise
    assert content["summary"] == f"It was refunded. [{refund.id}]"
    assert content["files"][0]["field"] == "refund_confirmation"
    assert file.record_id == refund.id
    assert file.image.startswith(b"\x89PNG")


def test_accepting_is_proposed_as_giving_up_the_whole_amount(engine: Engine) -> None:
    proposal_id = proposed(engine, ACCEPT, "ACCEPT")

    with Session(engine) as session:
        proposal = session.get_one(Proposal, proposal_id)
    assert proposal.action == Action.ACCEPT_DISPUTE
    assert proposal.destination == proposal.payment_id == ACCEPT.payment_id
    assert proposal.amount_paise == ACCEPT.amount_paise


@pytest.mark.parametrize("choice", ["MORE_PROOF", None])
def test_nothing_is_proposed_when_a_person_has_to_look(
    engine: Engine, choice: str | None
) -> None:
    run_id = advised(engine, FIGHT, choice)

    with Session(engine) as session, session.begin():
        assert propose_answer(session, run_id) is None


def test_proposing_twice_gives_the_same_proposal(engine: Engine) -> None:
    run_id = advised(engine, FIGHT, "FIGHT")

    with Session(engine) as session, session.begin():
        assert propose_answer(session, run_id) == propose_answer(session, run_id)


def test_the_file_shows_the_record_and_is_always_the_same() -> None:
    record = RecordRow.model_validate(DATA.records[0], from_attributes=True)

    assert draw(record) == draw(record)
    assert draw(record) != draw(record.model_copy(update={"id": "rec_other"}))


def test_signs_that_people_really_type_can_be_drawn() -> None:
    record = RecordRow.model_validate(DATA.records[0], from_attributes=True)
    typed = record.model_copy(update={"details": {"text": "“₹500 – it’s mine…”"}})
    plain = record.model_copy(update={"details": {"text": '"Rs. 500 - it\'s mine..."'}})

    assert draw(typed) == draw(plain)


def test_a_file_that_would_come_out_unreadable_is_refused() -> None:
    record = RecordRow.model_validate(DATA.records[0], from_attributes=True)
    hindi = record.model_copy(update={"details": {"text": "पैसा वापस करें"}})

    with pytest.raises(CannotDrawError):
        draw(hindi)


# --- The guard ----------------------------------------------------------------------


@pytest.mark.parametrize("choice", ["FIGHT", "ACCEPT"])
def test_every_answer_waits_for_a_person_however_small(
    engine: Engine, choice: str
) -> None:
    dispute = FIGHT if choice == "FIGHT" else ACCEPT
    with engine.begin() as connection:
        connection.execute(text("UPDATE oppslab.dispute SET amount_paise = 100"))

    decision = ask_guard(engine, proposed(engine, dispute, choice), dispute)

    assert (decision.outcome, decision.rule) == (Outcome.HOLD, Rule.DISPUTE_ANSWER)


@pytest.mark.parametrize("choice", ["FIGHT", "ACCEPT"])
def test_a_held_answer_is_in_the_list_of_what_needs_a_person(
    engine: Engine, choice: str
) -> None:
    dispute = FIGHT if choice == "FIGHT" else ACCEPT
    ready(engine, dispute, choice)
    store = LiveStore(engine)

    items = worklist(store.cases(), store.disputes(), store.waiting())

    waits = [item for item in items if item.group == Group.APPROVE]
    assert [(item.id, item.final) for item in waits] == [(dispute.id, True)]


@pytest.mark.parametrize(
    ("amount", "outcome"), [(1_000_000, Outcome.HOLD), (1_000_001, Outcome.BLOCK)]
)
def test_accepting_has_the_same_upper_limit_as_a_refund(
    engine: Engine, amount: int, outcome: Outcome
) -> None:
    with engine.begin() as connection:
        connection.execute(text(f"UPDATE oppslab.dispute SET amount_paise = {amount}"))

    accept = ask_guard(engine, proposed(engine, ACCEPT, "ACCEPT"), ACCEPT)
    # Fighting gives nothing away, so its amount doesn't matter.
    fight = ask_guard(engine, proposed(engine, FIGHT, "FIGHT"), FIGHT)

    assert accept.outcome == outcome
    assert fight.outcome == Outcome.HOLD


def test_a_dispute_gets_only_one_answer(engine: Engine) -> None:
    ready(engine, ACCEPT, "ACCEPT")

    again = ask_guard(engine, proposed(engine, ACCEPT, "ACCEPT"), ACCEPT)

    assert (again.outcome, again.rule) == (Outcome.BLOCK, Rule.NOT_REPEATED)


def forged(engine: Engine, proposal_id: UUID, change: str) -> None:
    with engine.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            text(f"UPDATE proposal SET {change} WHERE id = :id"), {"id": proposal_id}
        )


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        ("payment_id = 'pay_other'", Rule.PAYMENT_BELONGS),
        ("dispute_id = 'disp_invented'", Rule.PAYMENT_BELONGS),
        ("amount_paise = amount_paise + 1", Rule.WITHIN_PAYMENT),
        ("amount_paise = amount_paise - 1", Rule.WITHIN_PAYMENT),
        ("destination = 'fa_new_account'", Rule.ORIGINAL_PAYMENT),
        ("action = 'REFUND_ONE_PAYMENT'", Rule.ACTION_TYPE),
    ],
)
def test_a_changed_answer_is_blocked(engine: Engine, change: str, rule: Rule) -> None:
    proposal_id = proposed(engine, ACCEPT, "ACCEPT")
    forged(engine, proposal_id, change)

    decision = ask_guard(engine, proposal_id, ACCEPT)

    assert (decision.outcome, decision.rule) == (Outcome.BLOCK, rule)


def test_accepted_disputes_and_refunds_share_the_customers_limit(
    engine: Engine,
) -> None:
    """₹10,000 per customer covers everything they get back."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE oppslab.dispute SET customer_id = 'cust_same', "
                "amount_paise = 600000 WHERE id = ANY(:ids)"
            ),
            {"ids": [ACCEPT.id, OTHER.id]},
        )
    ready(engine, ACCEPT, "ACCEPT")

    second = ask_guard(engine, proposed(engine, OTHER, "ACCEPT"), ACCEPT)

    assert (second.outcome, second.rule) == (Outcome.BLOCK, Rule.TOTALS)


# --- The same money must not go back twice ------------------------------------------


@pytest.fixture
def disputed(engine: Engine) -> Iterator[tuple[Shop, str]]:
    """A ₹5,000 payment in Shortstop's own books that is also in dispute."""
    shop = Shop(engine)
    payment_id = shop.sell()
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE oppslab.dispute SET payment_id = :payment, "
                "amount_paise = 500000 WHERE id = :id"
            ),
            {"payment": payment_id, "id": ACCEPT.id},
        )
    yield shop, payment_id


def test_a_payment_isnt_refunded_after_its_dispute_was_accepted(
    engine: Engine,
    fake: FakeRazorpay,
    razorpay: Razorpay,
    disputed: tuple[Shop, str],
) -> None:
    shop, payment_id = disputed
    at_razorpay(fake, ACCEPT)["amount"] = 500_000
    proposal_id = ready(engine, ACCEPT, "ACCEPT")
    approve_it(engine, proposal_id, ACCEPT)
    run_once(engine, razorpay, NOW[ACCEPT.id])
    assert state(engine, proposal_id) == State.DONE

    refund = shop.refund(payment_id, 30_000)

    assert (refund.outcome, refund.rule) == (Outcome.BLOCK, Rule.WITHIN_PAYMENT)


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        ("open", Outcome.BLOCK),
        ("under_review", Outcome.BLOCK),
        ("lost", Outcome.BLOCK),
        # Anything we have never heard of is taken as a risk.
        ("something_new", Outcome.BLOCK),
        ("won", Outcome.ALLOW),
        ("closed", Outcome.ALLOW),
    ],
)
def test_a_payment_isnt_refunded_while_the_bank_may_give_it_back(
    engine: Engine, disputed: tuple[Shop, str], status: str, outcome: Outcome
) -> None:
    shop, payment_id = disputed
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE oppslab.dispute SET status = :s WHERE id = :id"),
            {"s": status, "id": ACCEPT.id},
        )

    assert shop.refund(payment_id, 30_000).outcome == outcome


@pytest.mark.parametrize(
    ("refunded", "status", "outcome"),
    [
        (500_000, "processed", Outcome.BLOCK),
        (1, "processed", Outcome.BLOCK),
        (500_000, "pending", Outcome.BLOCK),
        (500_000, "failed", Outcome.HOLD),
    ],
)
def test_a_dispute_isnt_accepted_after_a_refund(
    engine: Engine,
    disputed: tuple[Shop, str],
    refunded: int,
    status: str,
    outcome: Outcome,
) -> None:
    shop, payment_id = disputed
    shop.already_refunded(payment_id, refunded, status)

    accept = ask_guard(engine, proposed(engine, ACCEPT, "ACCEPT"), ACCEPT)

    assert accept.outcome == outcome


def test_a_dispute_isnt_accepted_while_a_refund_is_on_its_way(
    engine: Engine, disputed: tuple[Shop, str]
) -> None:
    shop, payment_id = disputed
    with engine.begin() as connection:
        connection.execute(text("UPDATE oppslab.dispute SET status = 'closed'"))
    assert shop.refund(payment_id, 30_000).outcome == Outcome.ALLOW

    accept = ask_guard(engine, proposed(engine, ACCEPT, "ACCEPT"), ACCEPT)

    assert (accept.outcome, accept.rule) == (Outcome.BLOCK, Rule.WITHIN_PAYMENT)


# --- The draft ----------------------------------------------------------------------


def test_a_held_reply_is_saved_as_a_draft_and_not_sent(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = ready(engine, FIGHT, "FIGHT")

    run_once(engine, razorpay, NOW[FIGHT.id])
    run_once(engine, razorpay, NOW[FIGHT.id])

    there = at_razorpay(fake, FIGHT)
    assert there["status"] == "open"
    assert isinstance(there["evidence"], dict)
    assert there["evidence"]["summary"].startswith("It was refunded.")
    assert len(there["evidence"]["refund_confirmation"]) == 1
    assert len(fake.documents) == 1  # The second run had nothing left to do.
    assert state(engine, proposal_id) == State.HELD


def test_it_says_why_a_draft_could_not_be_saved(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = ready(engine, FIGHT, "FIGHT")
    at_razorpay(fake, FIGHT)["status"] = "closed"
    said: list[str] = []

    run_once(engine, razorpay, NOW[FIGHT.id], tell=said.append)

    assert len(said) == 1
    assert "no draft yet, Razorpay answered 400" in said[0]
    assert state(engine, proposal_id) == State.HELD


def test_an_acceptance_has_no_draft(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    ready(engine, ACCEPT, "ACCEPT")

    run_once(engine, razorpay, NOW[ACCEPT.id])

    assert fake.changes == 0


# --- After a person said yes --------------------------------------------------------


def test_an_approved_reply_goes_from_open_to_under_review(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = ready(engine, FIGHT, "FIGHT")
    run_once(engine, razorpay, NOW[FIGHT.id])
    approve_it(engine, proposal_id, FIGHT)

    run_once(engine, razorpay, NOW[FIGHT.id])

    assert at_razorpay(fake, FIGHT)["status"] == "under_review"
    assert state(engine, proposal_id) == State.DONE
    with Session(engine) as session:
        assert session.get_one(Dispute, FIGHT.id).status == "under_review"
        events = session.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()
    assert [event.state for event in events] == [
        "proposed",
        "held",
        "held",  # The draft was saved.
        "approved",
        "sending",
        "done",
    ]
    assert "asha" in {event.actor for event in events}


def test_an_approved_acceptance_gives_up_the_money_once(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = ready(engine, ACCEPT, "ACCEPT")
    approve_it(engine, proposal_id, ACCEPT)

    run_once(engine, razorpay, NOW[ACCEPT.id])
    run_once(engine, razorpay, NOW[ACCEPT.id])

    there = at_razorpay(fake, ACCEPT)
    assert (there["status"], there["amount_deducted"]) == ("lost", ACCEPT.amount_paise)
    assert (fake.changes, state(engine, proposal_id)) == (1, State.DONE)


def test_nothing_is_sent_without_an_approval(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    ready(engine, FIGHT, "FIGHT")
    ready(engine, ACCEPT, "ACCEPT")

    for _ in range(3):
        run_once(engine, razorpay, min(NOW.values()))

    assert {item["status"] for item in fake.disputes} == {"open"}


@pytest.mark.parametrize("choice", ["FIGHT", "ACCEPT"])
def test_nothing_is_sent_after_the_deadline(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay, choice: str
) -> None:
    dispute = FIGHT if choice == "FIGHT" else ACCEPT
    proposal_id = ready(engine, dispute, choice)
    run_once(engine, razorpay, NOW[dispute.id])
    approve_it(engine, proposal_id, dispute)

    run_once(engine, razorpay, dispute.respond_by)

    assert at_razorpay(fake, dispute)["status"] == "open"
    assert state(engine, proposal_id) == State.APPROVED


def test_the_kill_switch_stops_drafts_and_answers(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    ready(engine, FIGHT, "FIGHT")
    accept = ready(engine, ACCEPT, "ACCEPT")
    approve_it(engine, accept, ACCEPT)
    set_switch(engine, stopped=True, reason="pause", by="tester")

    # Each at a time when its own deadline hasn't passed.
    for dispute in (FIGHT, ACCEPT):
        run_once(engine, razorpay, NOW[dispute.id])

    assert (fake.changes, fake.documents) == (0, [])


def test_a_changed_file_is_not_sent(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = ready(engine, FIGHT, "FIGHT")
    with engine.begin() as connection:
        connection.execute(text("UPDATE oppslab.proof_file SET image = 'other'"))

    with pytest.raises(ValueError, match="not the file"):
        run_once(engine, razorpay, NOW[FIGHT.id])

    assert (fake.documents, state(engine, proposal_id)) == ([], State.HELD)


# --- When the answer gets lost ------------------------------------------------------


@pytest.mark.parametrize("choice", ["FIGHT", "ACCEPT"])
@pytest.mark.parametrize(
    "fault", [Fault.LOST_REPLY, Fault.ERROR_AFTER, Fault.CRASH_AFTER]
)
def test_an_answer_that_got_through_is_found_and_not_repeated(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay, choice: str, fault: Fault
) -> None:
    dispute = FIGHT if choice == "FIGHT" else ACCEPT
    proposal_id = ready(engine, dispute, choice)
    now = NOW[dispute.id]
    run_once(engine, razorpay, now)
    approve_it(engine, proposal_id, dispute)
    before = fake.changes
    fake.faults = [fault]

    try:
        run_once(engine, razorpay, now)
    except Crash:
        assert state(engine, proposal_id) == State.SENDING
    run_once(engine, razorpay, now + timedelta(minutes=1))

    assert state(engine, proposal_id) == State.DONE
    assert fake.changes == before + 1


def test_an_answer_that_never_arrived_is_sent_again_after_a_wait(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = ready(engine, ACCEPT, "ACCEPT")
    now = NOW[ACCEPT.id]
    approve_it(engine, proposal_id, ACCEPT)
    fake.faults = [Fault.NEVER_ARRIVED]
    run_once(engine, razorpay, now)

    run_once(engine, razorpay, now + timedelta(seconds=119))
    assert (state(engine, proposal_id), fake.changes) == (State.UNCLEAR, 0)

    run_once(engine, razorpay, now + timedelta(seconds=120))
    assert (state(engine, proposal_id), fake.changes) == (State.DONE, 1)


def test_a_refused_answer_fails(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = ready(engine, ACCEPT, "ACCEPT")
    approve_it(engine, proposal_id, ACCEPT)
    at_razorpay(fake, ACCEPT)["status"] = "closed"

    run_once(engine, razorpay, NOW[ACCEPT.id])

    assert state(engine, proposal_id) == State.FAILED


def approved_acceptance(engine: Engine) -> UUID:
    proposal_id = ready(engine, ACCEPT, "ACCEPT")
    approve_it(engine, proposal_id, ACCEPT)
    return proposal_id


def test_a_refusal_after_a_lost_first_try_proves_nothing(
    engine: Engine,
    fake: FakeRazorpay,
    razorpay: Razorpay,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first try may have got through, and that may be why the second is refused."""
    proposal_id = approved_acceptance(engine)
    fake.faults = [Fault.NEVER_ARRIVED]
    run_once(engine, razorpay, NOW[ACCEPT.id])

    def refuse(dispute_id: str) -> str:
        raise RefusedError("Razorpay answered 400")

    monkeypatch.setattr(razorpay, "accept_dispute", refuse)
    run_once(engine, razorpay, NOW[ACCEPT.id] + timedelta(minutes=2))

    assert state(engine, proposal_id) == State.UNCLEAR


@pytest.mark.parametrize("status", ["lost", "won", "closed"])
def test_a_dispute_that_ended_some_other_way_is_not_our_success(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay, status: str
) -> None:
    proposal_id = ready(engine, FIGHT, "FIGHT")
    run_once(engine, razorpay, NOW[FIGHT.id])
    approve_it(engine, proposal_id, FIGHT)
    fake.faults = [Fault.NEVER_ARRIVED]
    run_once(engine, razorpay, NOW[FIGHT.id])
    at_razorpay(fake, FIGHT)["status"] = status

    run_once(engine, razorpay, NOW[FIGHT.id] + timedelta(minutes=1))

    assert state(engine, proposal_id) == State.FAILED


def test_it_gives_up_after_three_tries_and_leaves_it_to_a_person(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = approved_acceptance(engine)
    fake.faults = [Fault.NEVER_ARRIVED] * 5

    for minutes in range(0, 20, 2):
        run_once(engine, razorpay, NOW[ACCEPT.id] + timedelta(minutes=minutes))

    assert len(fake.faults) == 2
    assert state(engine, proposal_id) == State.UNCLEAR


def test_a_refused_key_uses_nothing_up(engine: Engine, fake: FakeRazorpay) -> None:
    proposal_id = approved_acceptance(engine)
    settings = ExecutorSettings(
        razorpay_key_id=FAKE_KEY, razorpay_key_secret=SecretStr("wrong")
    )

    with pytest.raises(KeyRefusedError):
        run_once(engine, Razorpay(settings, transport=fake.transport()), NOW[ACCEPT.id])

    assert (state(engine, proposal_id), fake.changes) == (State.APPROVED, 0)


def test_an_answer_that_changed_nothing_is_not_called_done(
    engine: Engine, razorpay: Razorpay, monkeypatch: pytest.MonkeyPatch
) -> None:
    proposal_id = approved_acceptance(engine)
    monkeypatch.setattr(razorpay, "accept_dispute", lambda dispute_id: "open")

    run_once(engine, razorpay, NOW[ACCEPT.id])

    assert state(engine, proposal_id) == State.UNCLEAR


def test_the_refund_program_refuses_a_dispute_even_when_told_to_send_it(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = approved_acceptance(engine)

    with pytest.raises(NotReady):
        send_refund(engine, razorpay, proposal_id, NOW[ACCEPT.id])

    assert (fake.requests, state(engine, proposal_id)) == (0, State.APPROVED)


def test_the_refund_program_leaves_disputes_alone(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = ready(engine, ACCEPT, "ACCEPT")
    approve_it(engine, proposal_id, ACCEPT)

    run_refunds(engine, razorpay, NOW[ACCEPT.id])

    assert (fake.requests, state(engine, proposal_id)) == (0, State.APPROVED)


# --- What the person sees -----------------------------------------------------------


def test_the_reviewer_sees_the_words_the_files_and_the_deadline(
    engine: Engine,
) -> None:
    proposal_id = ready(engine, FIGHT, "FIGHT")
    (refund,) = on_file(DATA, FIGHT, "refund")

    with Session(engine) as session:
        shown = review(session, proposal_id)

    for part in ("SUBMIT_REPLY", FIGHT.id, "It was refunded.", refund.id, "Answer by"):
        assert part in shown


@pytest.mark.parametrize(
    "change", ["content = replace(content, 'refunded', 'delivered')", "content = NULL"]
)
def test_changing_the_words_ends_the_approval(
    engine: Engine, fake: FakeRazorpay, razorpay: Razorpay, change: str
) -> None:
    proposal_id = ready(engine, FIGHT, "FIGHT")
    run_once(engine, razorpay, NOW[FIGHT.id])
    approve_it(engine, proposal_id, FIGHT)
    forged(engine, proposal_id, change)

    run_once(engine, razorpay, NOW[FIGHT.id])

    assert at_razorpay(fake, FIGHT)["status"] == "open"
    assert state(engine, proposal_id) == State.HELD
