"""Runs the rules and the agent on every case of a split, then saves the report."""

import argparse
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from oppslab.casefile import CaseFile, open_records, read_case
from oppslab.claude import ClaudeModel
from oppslab.config import Settings
from oppslab.models import DisputeAnswer, Recommendation
from oppslab.reviewer import PROMPT_VERSION, Model, Review, review
from oppslab.reviews import save
from oppslab.rulebook import Reason
from oppslab.rules import recommend
from oppslab.scoring import Attempt, Result, Results, write_report

REPORTS = Path("reports")
# Seconds to wait before each new try when the model's service is busy.
WAITS = (10, 30)


class AlreadyScoredError(Exception):
    pass


def report_path(split: str, release: str | None, folder: Path = REPORTS) -> Path:
    """Where the report goes. Refuses to score the locked cases twice for a release.

    Looking at the locked scores after every change would slowly tune the agent to
    them, and they would stop meaning anything.
    """
    if split == "practice":
        return folder / "scores-practice.md"
    if not release or not re.fullmatch(r"v\d+\.\d+(\.\d+)?", release):
        raise ValueError("the locked cases need a release like v2.0")
    path = folder / f"scores-{release}.md"
    if path.exists():
        raise AlreadyScoredError(f"{release} already has its scores, in {path}")
    return path


def score_split(
    split: str,
    model: Model,
    settings: Settings,
    effort: str,
    *,
    workers: int = 4,
    wait: Callable[[float], None] = time.sleep,
) -> Results:
    engine = create_engine(settings.database_url)
    with Session(engine, expire_on_commit=False) as owner:
        answers = owner.scalars(
            select(DisputeAnswer)
            .where(DisputeAnswer.split == split)
            .order_by(DisputeAnswer.dispute_id)
        ).all()

    pool = ThreadPoolExecutor(workers)
    try:
        rows = list(
            pool.map(
                lambda answer: score_case(answer, model, settings, engine, wait),
                answers,
            )
        )
    finally:
        # After a bug, don't pay for the cases that haven't started.
        pool.shutdown(cancel_futures=True)
        engine.dispose()
    return Results(rows, split, model.name, PROMPT_VERSION, effort)


def score_case(
    answer: DisputeAnswer,
    model: Model,
    settings: Settings,
    engine: Engine,
    wait: Callable[[float], None],
) -> Result:
    with open_records(settings) as records:
        file = read_case(records, answer.dispute_id)
        rules = recommend(file, Reason(answer.reason))
        result = review_patiently(file, model, wait)
    with Session(engine) as owner, owner.begin():
        save(owner, result)
    return Result(
        dispute_id=answer.dispute_id,
        variant=answer.variant,
        expected=Recommendation(answer.recommendation),
        rules=rules.recommendation if rules else None,
        agent=Attempt(
            recommendation=result.recommendation,
            stop_reason=result.stop_reason,
            detail=result.detail,
            has_draft=result.draft is not None,
            draft_problem=result.draft_problem,
            corrections=result.corrections,
            cost_microusd=result.cost_microusd,
            duration_ms=result.duration_ms,
        ),
    )


def review_patiently(
    file: CaseFile, model: Model, wait: Callable[[float], None]
) -> Review:
    """Try again when the service is busy. That says nothing about the agent."""
    # As if each dispute were answered the moment it was raised.
    now = file.dispute.created_at
    result = review(file, now, model)
    spent = result.cost_microusd
    for seconds in WAITS:
        busy = "model_error" in (result.stop_reason, *split_problem(result))
        if not busy:
            break
        wait(seconds)
        result = review(file, now, model)
        spent += result.cost_microusd
    return replace(result, cost_microusd=spent)


def split_problem(result: Review) -> list[str]:
    return (result.draft_problem or "").split(": ")


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the rules and the agent.")
    parser.add_argument("split", choices=["practice", "locked"])
    parser.add_argument("--release", help="needed for the locked cases, like v2.0")
    options = parser.parse_args()
    settings = Settings()
    if settings.anthropic_api_key is None:
        parser.error("set ANTHROPIC_API_KEY first")
    try:
        path = report_path(options.split, options.release)
    except (AlreadyScoredError, ValueError) as error:
        parser.error(str(error))
    with ClaudeModel(settings) as model:
        results = score_split(options.split, model, settings, settings.agent_effort)
    if not results.rows:
        parser.error("there are no test cases yet, so run `make data` first")
    report = write_report(results)
    path.parent.mkdir(exist_ok=True)
    path.write_text(report)
    print(report)
