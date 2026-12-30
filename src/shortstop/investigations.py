"""Saves investigations, plays them back, and runs them from the command line."""

import argparse
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

from langchain_core.exceptions import ModelAPIError
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from shortstop.causes import RIGHT_ACTION, Cause
from shortstop.claude import ClaudeModel
from shortstop.config import Settings
from shortstop.investigator import (
    Investigation,
    Price,
    investigate,
)
from shortstop.models import (
    AnswerComponent,
    AnswerKey,
    InvestigationFinding,
    InvestigationRecord,
    InvestigationStep,
)
from shortstop.money import paise_to_rupees
from shortstop.rules import explain
from shortstop.tools import RESULT_TYPES, Toolbox, open_toolbox


class LockedCaseError(Exception):
    pass


def save(session: Session, run: Investigation) -> UUID:
    """Save a run with every step. The caller commits."""
    run_id = uuid4()
    session.add(
        InvestigationRecord(
            id=run_id,
            case_id=run.case_id,
            model=run.model,
            prompt_version=run.prompt_version,
            stop_reason=run.stop_reason,
            detail=run.detail,
            explanation=run.explanation,
            confidence=run.confidence,
            tool_calls=run.tool_calls,
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            cost_microusd=run.cost_microusd,
            duration_ms=run.duration_ms,
        )
    )
    session.flush()
    session.add_all(
        InvestigationFinding(
            investigation_id=run_id,
            position=position,
            cause=part.cause,
            action=RIGHT_ACTION[part.cause],
            amount_paise=part.amount_paise,
            evidence_ids=part.evidence_ids,
        )
        for position, part in enumerate(run.findings, start=1)
    )
    session.add_all(
        InvestigationStep(
            investigation_id=run_id,
            position=position,
            kind=step.kind,
            content=step.content,
        )
        for position, step in enumerate(run.steps, start=1)
    )
    session.flush()
    return run_id


def replay(session: Session, run_id: UUID) -> Investigation:
    """Run a saved investigation again from its steps, without a model or the tools.

    Today's checks are applied to the old replies, so this also shows whether a change
    to the checks would have changed the answer.
    """
    record = session.get_one(InvestigationRecord, run_id)
    saved = session.scalars(
        select(InvestigationStep)
        .where(InvestigationStep.investigation_id == run_id)
        .order_by(InvestigationStep.position)
    ).all()
    run = investigate(
        record.case_id,
        SavedModel(record.model, [s.content for s in saved if s.kind == "model"]),
        SavedTools([s.content for s in saved if s.kind == "tool"]),
        clock=lambda: 0,
    )
    if run.stop_reason == "model_error":
        # The saved replies ran out where time, money or the service did.
        run = replace(run, stop_reason=record.stop_reason, detail=record.detail)
    return replace(
        run, cost_microusd=record.cost_microusd, duration_ms=record.duration_ms
    )


class SavedModel:
    price = Price("0", "0")  # The original cost is already saved.

    def __init__(self, name: str, replies: list[dict[str, Any]]) -> None:
        self.name = name
        self.replies = iter(replies)

    def reply(
        self,
        messages: Sequence[BaseMessage],
        tools: Sequence[Callable[..., Any]],
        seconds: float,
    ) -> AIMessage:
        saved = next(self.replies, None)
        if saved is None:
            raise ModelAPIError("there are no more saved replies")
        return AIMessage(
            content=saved["text"],
            tool_calls=saved["tool_calls"],
            usage_metadata={
                "input_tokens": saved["input_tokens"],
                "output_tokens": saved["output_tokens"],
                "total_tokens": saved["input_tokens"] + saved["output_tokens"],
            },
        )


class SavedTools:
    """Gives back each saved result in the order the tools were called."""

    def __init__(self, results: list[dict[str, Any]]) -> None:
        self.results = iter(results)

    def __getattr__(self, name: str) -> Callable[..., Any]:
        def play_back(*_: object, **__: object) -> BaseModel:
            saved = next(self.results)["result"]
            if isinstance(saved, str):
                raise ValueError(saved.removeprefix("Error: "))
            return RESULT_TYPES[name].model_validate(saved)

        return play_back


# --- Command line -------------------------------------------------------------------


def refuse_locked(session: Session, case_id: str) -> None:
    split = session.scalar(select(AnswerKey.split).where(AnswerKey.case_id == case_id))
    if split == "locked":
        raise LockedCaseError(
            f"{case_id} is locked for final scoring, so it can't be used for practice"
        )


def pick_practice_cases(session: Session, tools: Toolbox, wanted: int) -> list[str]:
    """Practice cases that the rules can't solve, of as many kinds as possible."""
    turn = func.row_number().over(
        partition_by=AnswerKey.variant, order_by=AnswerKey.case_id
    )
    in_turns = (
        select(AnswerKey.case_id)
        .where(AnswerKey.split == "practice")
        .order_by(turn, AnswerKey.variant)
    )
    left = (c for c in session.scalars(in_turns).all() if explain(tools, c) is None)
    return [case_id for _, case_id in zip(range(wanted), left, strict=False)]


def right_causes(session: Session, case_id: str) -> set[Cause] | None:
    """The answer key's causes, or None for a real case that has no answer key."""
    if session.get(AnswerKey, case_id) is None:
        return None
    causes = session.scalars(
        select(AnswerComponent.cause).where(AnswerComponent.case_id == case_id)
    )
    return {Cause(cause) for cause in causes} or {Cause.UNKNOWN}


def describe(run: Investigation, expected: set[Cause] | None) -> str:
    if expected is None:
        verdict = "no answer key"
    elif run.causes == expected:
        verdict = "RIGHT"
    elif run.findings:
        verdict = "WRONG"
    else:
        verdict = "missed"
    lines = [f"{verdict}: {run.case_id} -> {', '.join(sorted(run.causes))}"]
    lines += [
        f"    {part.cause} ₹{paise_to_rupees(part.amount_paise)} "
        f"from {', '.join(part.evidence_ids)}"
        for part in run.findings
    ]
    if run.stop_reason != "answered":
        lines.append(f"    {run.stop_reason}: {run.detail or 'gave no answer'}")
    lines.append(
        f"    {run.tool_calls} lookups, {run.duration_ms / 1000:.1f} s, "
        f"${run.cost_microusd / 1_000_000:.4f}"
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Investigate mismatch cases.")
    parser.add_argument("case_ids", nargs="*")
    parser.add_argument(
        "--practice", type=int, default=0, help="investigate this many practice cases"
    )
    options = parser.parse_args()
    settings = Settings()
    if settings.anthropic_api_key is None:
        parser.error("set ANTHROPIC_API_KEY first")
    model = ClaudeModel(settings)
    engine = create_engine(settings.database_url)
    right = 0
    with open_toolbox(settings) as tools, Session(engine) as owner:
        for case_id in options.case_ids:
            refuse_locked(owner, case_id)
        case_ids = options.case_ids or pick_practice_cases(
            owner, tools, options.practice
        )
        if not case_ids:
            parser.error("give a case ID, or --practice 10 after `make data`")
        for case_id in case_ids:
            run = investigate(case_id, model, tools)
            save(owner, run)
            owner.commit()
            expected = right_causes(owner, case_id)
            right += run.causes == expected
            print(describe(run, expected), flush=True)
    print(f"\n{right} of {len(case_ids)} right.")
