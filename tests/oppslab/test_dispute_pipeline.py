"""One command takes a dispute from the agent to the guard."""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from conftest import empty_tables
from files import collect, draft, on_file, practice, recommend
from langchain_core.exceptions import ModelConnectionError
from scripted import ScriptedModel
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from oppslab.models import DisputeRunRecord
from oppslab.pipeline import answer, new_disputes
from oppslab.rulebook import Choice
from oppslab.testdata import DisputeData, generate, load
from oppslab.tools import DisputeToolbox
from shortstop.answers import LockedCaseError
from shortstop.config import Settings
from shortstop.guard import Outcome
from shortstop.models import AuditEvent, Proposal
from shortstop.tools import open_toolbox

HOUR = timedelta(hours=1)


@pytest.fixture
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


def test_a_fight_ends_up_waiting_for_a_person(
    engine: Engine, data: DisputeData, desk: DisputeToolbox
) -> None:
    dispute = practice(data, "refund_on_the_statement")
    (refund,) = on_file(data, dispute, "refund")
    model = ScriptedModel(
        collect(refund.id),
        recommend(Choice.FIGHT, refund.id),
        draft(("The full amount was refunded.", [refund.id])),
    )

    ended = answer(engine, desk, model, dispute.id, dispute.created_at + HOUR)

    assert (ended.run.choice, ended.outcome) == (Choice.FIGHT, Outcome.HOLD)
    with Session(engine) as session:
        proposal = session.scalars(select(Proposal)).one()
        run = session.scalars(select(DisputeRunRecord)).one()
        times = session.scalars(select(AuditEvent.at)).all()
    assert (proposal.dispute_id, proposal.dispute_run_id) == (dispute.id, run.id)
    # One clock for the whole story, or the steps would seem to be out of order.
    assert set(times) == {dispute.created_at + HOUR}


def test_nothing_is_proposed_when_more_proof_is_needed(
    engine: Engine, data: DisputeData, desk: DisputeToolbox
) -> None:
    dispute = practice(data, "bare_scan_and_a_denial")
    model = ScriptedModel(collect(), recommend(Choice.MORE_PROOF))

    ended = answer(engine, desk, model, dispute.id, dispute.created_at + HOUR)

    assert (ended.run.choice, ended.outcome) == (Choice.MORE_PROOF, None)
    with Session(engine) as session:
        assert session.scalars(select(Proposal)).all() == []


def test_a_locked_dispute_is_refused_before_the_model_sees_it(
    engine: Engine, data: DisputeData, desk: DisputeToolbox
) -> None:
    locked = next(a.dispute_id for a in data.answers if a.split == "locked")
    model = ScriptedModel()

    with pytest.raises(LockedCaseError):
        answer(engine, desk, model, locked, data.disputes[0].created_at)

    assert model.seen == []


def test_new_disputes_are_open_unlocked_and_the_most_urgent_first(
    engine: Engine, data: DisputeData, desk: DisputeToolbox
) -> None:
    unlocked = {a.dispute_id for a in data.answers if a.split == "practice"}
    start = min(dispute.created_at for dispute in data.disputes)
    mine = sorted(
        (d for d in data.disputes if d.id in unlocked), key=lambda d: d.respond_by
    )
    assert new_disputes(engine, start) == [dispute.id for dispute in mine]

    first, second, third, fourth, *_ = mine
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE oppslab.dispute SET status = 'under_review' WHERE id = :id"),
            {"id": second.id},
        )
    # One that ended because the model was down may be tried again. The other not.
    down = ScriptedModel(ModelConnectionError("down"))
    answer(engine, desk, down, third.id, third.created_at)
    model = ScriptedModel(collect(), recommend(Choice.MORE_PROOF))
    answer(engine, desk, model, fourth.id, fourth.created_at)

    left = new_disputes(engine, first.respond_by)

    assert first.id not in left and second.id not in left
    assert third.id in left
    assert fourth.id not in left
