"""One case from start to finish: rules first, then the agent, then the guard."""

from collections.abc import Iterator

import pytest
from scripted import ScriptedModel, answer
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session
from test_investigator import practice

from shortstop.answers import LockedCaseError
from shortstop.app.live import LiveStore
from shortstop.models import InvestigationRecord, Proposal
from shortstop.pipeline import RULES, Ended, handle, new_cases
from shortstop.testdata.generator import Dataset
from shortstop.tools import Toolbox


@pytest.fixture(autouse=True)
def clean_up(engine: Engine, test_cases: Dataset) -> Iterator[None]:
    yield
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE audit_event, approval, proposal_state, guard_decision, "
                "proposal, investigation_step, investigation_finding, investigation"
            )
        )


def test_a_case_the_rules_solve_never_reaches_the_model(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "fee_not_booked")
    model = ScriptedModel()  # It has nothing to say, so asking it would fail.

    ended = handle(engine, tools, model, case.id)

    assert ended is not None
    assert (ended.solved_by, ended.causes) == (RULES, ["FEE_DEDUCTED"])
    with Session(engine) as session:
        record = session.scalars(select(InvestigationRecord)).one()
        proposal = session.scalars(select(Proposal)).one()
    assert (record.model, record.tool_calls, record.cost_microusd) == (RULES, 0, 0)
    assert proposal.action == "RECORD_FEE"
    assert proposal.amount_paise == case.parts[0].amount_paise
    assert ended.outcomes in (["ALLOW"], ["HOLD"])


def test_a_case_the_rules_leave_goes_to_the_model_and_then_the_guard(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "dispute_and_fee")
    findings = [(part.cause, part.evidence_ids) for part in case.parts]
    model = ScriptedModel(case.look_at_everything(), answer(*findings))

    ended = handle(engine, tools, model, case.id)

    assert ended == Ended(
        case_id=case.id,
        solved_by="scripted",
        causes=["DISPUTE_DEDUCTED", "FEE_DEDUCTED"],
        outcomes=ended.outcomes if ended else [],
    )
    assert len(ended.outcomes) == 2


def test_without_a_model_a_hard_case_is_left_for_later(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "dispute_and_fee")

    assert handle(engine, tools, None, case.id) is None

    with Session(engine) as session:
        count = select(func.count()).select_from(InvestigationRecord)
        assert session.scalar(count) == 0


def test_a_locked_case_is_refused(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    locked = next(key for key in test_cases.answers if key.split == "locked")

    with pytest.raises(LockedCaseError):
        handle(engine, tools, None, locked.case_id)


def test_new_cases_are_the_unlocked_ones_nobody_has_looked_at(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    practice_ids = {k.case_id for k in test_cases.answers if k.split == "practice"}
    assert set(new_cases(engine)) == practice_ids

    done = practice(test_cases, "fee_not_booked").id
    handle(engine, tools, None, done)

    assert set(new_cases(engine)) == practice_ids - {done}


def test_the_screens_say_that_a_rule_solved_it(
    engine: Engine, tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "in_next_settlement")
    handle(engine, tools, None, case.id)

    (run,) = LiveStore(engine).runs(case.id)

    assert (run.model, run.steps) == (RULES, [])
    assert [finding.cause for finding in run.findings] == ["SETTLED_LATER"]
