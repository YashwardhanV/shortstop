"""From a finished investigation, through proposals, to the guard's answer."""

from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID

import pytest
from scripted import ScriptedModel, answer
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session
from test_investigator import practice

from shortstop.guard import Outcome, decide
from shortstop.guard_cli import main
from shortstop.investigations import save
from shortstop.investigator import investigate
from shortstop.models import GuardSwitch, Payment, Proposal, Refund
from shortstop.proposals import propose
from shortstop.testdata.generator import Dataset
from shortstop.tools import Toolbox


@pytest.fixture(autouse=True)
def clean_up(engine: Engine, test_cases: Dataset) -> Iterator[None]:
    yield
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE audit_event, approval, proposal_state, guard_decision, "
                "proposal, investigation_step, "
                "investigation_finding, investigation"
            )
        )
        connection.execute(text("UPDATE guard_switch SET stopped = false"))


def investigated(
    engine: Engine, tools: Toolbox, data: Dataset, variant: str, *, solved: bool = True
) -> UUID:
    """A saved run in which the scripted model gets this kind of case right."""
    case = practice(data, variant)
    found = [(p.cause, p.evidence_ids) for p in case.parts] if solved else []
    model = ScriptedModel(case.look_at_everything(), answer(*found))
    with Session(engine) as session, session.begin():
        return save(session, investigate(case.id, model, tools))


def proposals_for(engine: Engine, run_id: UUID) -> list[Proposal]:
    with Session(engine) as session, session.begin():
        ids = propose(session, run_id)
    with Session(engine) as session:
        return [session.get_one(Proposal, proposal_id) for proposal_id in ids]


def test_a_double_charge_becomes_a_refund_of_the_whole_second_payment(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "one_order_paid_twice")
    run_id = investigated(engine, tools, test_cases, "one_order_paid_twice")

    (proposal,) = proposals_for(engine, run_id)

    payment = next(p for p in test_cases.payments if p.id == case.payment_id)
    assert proposal.action == "REFUND_ONE_PAYMENT"
    assert proposal.payment_id == proposal.destination == payment.id
    # What the customer paid, and not the smaller amount that arrived after the fee.
    assert proposal.amount_paise == payment.amount_paise


@pytest.mark.parametrize(("status", "taken_off"), [("processed", 1), ("failed", 0)])
def test_money_already_returned_is_taken_off_the_refund(
    engine: Engine, tools: Toolbox, test_cases: Dataset, status: str, taken_off: int
) -> None:
    case = practice(test_cases, "one_order_paid_twice")
    run_id = investigated(engine, tools, test_cases, "one_order_paid_twice")
    earlier = Refund(
        id="rfnd_earlier",
        payment_id=case.payment_id,
        amount_paise=1_000,
        status=status,
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    with Session(engine) as session, session.begin():
        session.add(earlier)
    try:
        (proposal,) = proposals_for(engine, run_id)
    finally:
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM refund WHERE id = 'rfnd_earlier'"))

    payment = next(p for p in test_cases.payments if p.id == case.payment_id)
    assert proposal.amount_paise == payment.amount_paise - 1_000 * taken_off


def test_each_cause_gets_its_own_proposal(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "refund_and_fee")
    run_id = investigated(engine, tools, test_cases, "refund_and_fee")

    refund, fee = proposals_for(engine, run_id)

    assert (refund.action, fee.action) == ("LINK_REFUND", "RECORD_FEE")
    assert [refund.amount_paise, fee.amount_paise] == [
        part.amount_paise for part in case.parts
    ]
    assert refund.destination is fee.destination is None
    assert refund.evidence_ids == case.parts[0].evidence_ids


def test_unknown_goes_to_a_person(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    run_id = investigated(
        engine, tools, test_cases, "unexplained_deduction", solved=False
    )

    (proposal,) = proposals_for(engine, run_id)

    assert (proposal.action, proposal.amount_paise) == ("SEND_TO_PERSON", 0)
    assert decide(engine, proposal.id).outcome == Outcome.ALLOW


def test_an_amount_below_zero_is_proposed_as_its_size(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    """A mistyped reference explains a negative difference. Its size is what counts."""
    case = practice(test_cases, "reference_mistyped")
    run_id = investigated(engine, tools, test_cases, "reference_mistyped")

    (proposal,) = proposals_for(engine, run_id)

    assert case.parts[0].amount_paise < 0
    assert proposal.amount_paise == -case.parts[0].amount_paise


def test_proposing_twice_gives_the_same_proposals(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    run_id = investigated(engine, tools, test_cases, "refund_and_fee")

    first = [proposal.id for proposal in proposals_for(engine, run_id)]
    second = [proposal.id for proposal in proposals_for(engine, run_id)]

    assert first == second


def test_a_missing_run_is_an_error(session: Session) -> None:
    with pytest.raises(LookupError, match="no investigation"):
        propose(session, UUID(int=0))


# --- The command line ---------------------------------------------------------------


@pytest.fixture
def test_database(
    monkeypatch: pytest.MonkeyPatch, engine: Engine
) -> pytest.MonkeyPatch:
    url = engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    return monkeypatch


def test_the_switch_can_be_thrown_without_the_agent(
    test_database: pytest.MonkeyPatch,
    engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def switch() -> GuardSwitch:
        with Session(engine) as session:
            return session.scalars(select(GuardSwitch)).one()

    main(["stop", "odd refunds"])
    assert (switch().stopped, switch().reason) == (True, "odd refunds")

    main(["status"])
    assert "STOPPED: odd refunds" in capsys.readouterr().out

    main(["start", "all clear"])
    assert not switch().stopped


def test_checking_a_run_shows_what_the_guard_said(
    test_database: pytest.MonkeyPatch,
    engine: Engine,
    tools: Toolbox,
    test_cases: Dataset,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_id = investigated(engine, tools, test_cases, "one_order_paid_twice")
    with Session(engine) as session:
        case = practice(test_cases, "one_order_paid_twice")
        amount = session.get_one(Payment, case.payment_id).amount_paise

    main(["check", str(run_id)])

    shown = capsys.readouterr().out
    assert "REFUND_ONE_PAYMENT" in shown
    expected = (
        "ALLOW" if amount <= 50_000 else "HOLD" if amount <= 1_000_000 else "BLOCK"
    )
    assert expected in shown
