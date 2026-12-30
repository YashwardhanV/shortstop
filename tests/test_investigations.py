"""Saving a run and playing it back."""

import pytest
from scripted import ScriptedModel, answer
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session
from test_investigator import practice

from shortstop.answers import LockedCaseError, refuse_locked
from shortstop.causes import Cause, Part
from shortstop.investigations import (
    pick_practice_cases,
    replay,
    save,
)
from shortstop.investigator import Limits, investigate
from shortstop.models import InvestigationFinding, InvestigationRecord
from shortstop.rules import explain
from shortstop.testdata.generator import Dataset
from shortstop.tools import Toolbox


def test_a_saved_run_replays_to_the_same_answer_without_model_or_tools(
    tools: Toolbox, test_cases: Dataset, session: Session
) -> None:
    case = practice(test_cases, "refund_and_fee")
    findings = [(part.cause, part.evidence_ids) for part in case.parts]
    original = investigate(
        case.id, ScriptedModel(case.look_at_everything(), answer(*findings)), tools
    )

    run_id = save(session, original)
    session.expire_all()
    again = replay(session, run_id)

    assert again.findings == original.findings != []
    assert again.steps == original.steps
    assert again.cost_microusd == original.cost_microusd


def test_a_run_that_hit_a_limit_replays_to_the_same_stop(
    tools: Toolbox, test_cases: Dataset, session: Session
) -> None:
    case = practice(test_cases, "never_settled")
    look = case.look_at_everything()
    original = investigate(
        case.id, ScriptedModel(look), tools, limits=Limits(cost_microusd=1)
    )
    assert original.stop_reason == "out_of_budget"

    again = replay(session, save(session, original))

    assert (again.stop_reason, again.tool_calls) == ("out_of_budget", 5)


def test_the_saved_record_says_what_was_found_and_what_to_do(
    tools: Toolbox, test_cases: Dataset, session: Session
) -> None:
    case = practice(test_cases, "fee_not_booked")
    (part,) = case.parts
    model = ScriptedModel(
        case.look_at_everything(), answer((part.cause, part.evidence_ids))
    )

    run_id = save(session, investigate(case.id, model, tools))

    record = session.get_one(InvestigationRecord, run_id)
    assert (record.case_id, record.model) == (case.id, "scripted")
    assert (record.stop_reason, record.confidence) == ("answered", "high")
    assert (record.input_tokens, record.output_tokens) == (200, 20)
    assert record.cost_microusd == 450
    finding = session.scalars(
        select(InvestigationFinding).where(
            InvestigationFinding.investigation_id == run_id
        )
    ).one()
    assert (finding.cause, finding.action) == ("FEE_DEDUCTED", "RECORD_FEE")
    assert Part(
        Cause(finding.cause), finding.amount_paise, finding.evidence_ids
    ) == Part(Cause(part.cause), part.amount_paise, part.evidence_ids)


def test_the_agents_login_cannot_read_saved_runs(agent_engine: Engine) -> None:
    with (
        agent_engine.connect() as connection,
        pytest.raises(Exception, match="permission denied for table investigation"),
    ):
        connection.execute(text("SELECT * FROM investigation"))


def test_picks_different_practice_cases_that_the_rules_leave(
    tools: Toolbox, test_cases: Dataset, session: Session
) -> None:
    keys = {key.case_id: key for key in test_cases.answers}

    picked = pick_practice_cases(session, tools, 10)

    assert len(picked) == len({keys[case_id].variant for case_id in picked}) == 10
    assert all(keys[case_id].split == "practice" for case_id in picked)
    assert all(explain(tools, case_id) is None for case_id in picked)


def test_refuses_to_investigate_a_locked_case(
    test_cases: Dataset, session: Session
) -> None:
    locked = next(key for key in test_cases.answers if key.split == "locked")

    with pytest.raises(LockedCaseError):
        refuse_locked(session, locked.case_id)
