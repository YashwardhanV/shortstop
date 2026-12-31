"""Runs the rules and the agent on every case of a split, then saves the report."""

import argparse
import re
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from shortstop.answers import right_causes
from shortstop.claude_code import PRICES, ClaudeCodeModel
from shortstop.config import Settings
from shortstop.gemini import GeminiModel
from shortstop.investigations import save
from shortstop.investigator import PROMPT_VERSION, Investigation, Model, investigate
from shortstop.models import AnswerKey
from shortstop.resume import Progress, UnfinishedError, progress_file, score_all
from shortstop.rules import explain
from shortstop.scoring import Attempt, Result, Results, write_report
from shortstop.tools import Toolbox, open_toolbox

REPORTS = Path("reports")
# Seconds to wait before each new try when the model's service is busy.
WAITS = (10, 30)


class AlreadyScoredError(Exception):
    pass


def report_path(
    split: str, release: str | None, folder: Path = REPORTS, prefix: str = "scores"
) -> Path:
    """Where the report goes. Refuses to score the locked cases twice for a release.

    Looking at the locked scores after every change would slowly tune the agent to
    them, and they would stop meaning anything.
    """
    if split == "practice":
        return folder / f"{prefix}-practice.md"
    if not release or not re.fullmatch(r"v\d+\.\d+(\.\d+)?", release):
        raise ValueError("the locked cases need a release like v0.1")
    path = folder / f"{prefix}-{release}.md"
    if path.exists():
        raise AlreadyScoredError(f"{release} already has its scores, in {path}")
    return path


def score_split(
    split: str,
    model: Model,
    settings: Settings,
    effort: str,
    *,
    # One is enough: a free key allows about as many requests as one worker makes.
    workers: int = 1,
    wait: Callable[[float], None] = time.sleep,
    progress: Progress[Result] | None = None,
) -> Results:
    engine = create_engine(settings.database_url)
    with Session(engine) as owner:
        variants = {
            key.case_id: key.variant
            for key in owner.scalars(
                select(AnswerKey)
                .where(AnswerKey.split == split)
                .order_by(AnswerKey.case_id)
            )
        }

    def score(case_id: str) -> Result:
        return score_case(case_id, variants[case_id], model, settings, engine, wait)

    try:
        rows = score_all(
            list(variants),
            score,
            lambda row: row.agent.stop_reason != "model_error",
            progress,
            workers,
        )
    finally:
        engine.dispose()
    return Results(rows, split, model.name, PROMPT_VERSION, effort)


def score_case(
    case_id: str,
    variant: str,
    model: Model,
    settings: Settings,
    engine: Engine,
    wait: Callable[[float], None],
) -> Result:
    with open_toolbox(settings) as tools:
        parts = explain(tools, case_id)
        run = investigate_patiently(case_id, model, tools, wait)
    with Session(engine) as owner, owner.begin():
        save(owner, run)
        expected = right_causes(owner, case_id)
    assert expected is not None
    return Result(
        case_id=case_id,
        variant=variant,
        expected=frozenset(expected),
        rules=None if parts is None else frozenset(part.cause for part in parts),
        agent=Attempt(
            frozenset(run.causes),
            run.stop_reason,
            run.detail,
            run.cost_microusd,
            run.duration_ms,
        ),
    )


def investigate_patiently(
    case_id: str, model: Model, tools: Toolbox, wait: Callable[[float], None]
) -> Investigation:
    """Try again when the service is busy. That says nothing about the agent."""
    run = investigate(case_id, model, tools)
    spent = run.cost_microusd
    for seconds in WAITS:
        if run.stop_reason != "model_error":
            break
        wait(seconds)
        run = investigate(case_id, model, tools)
        spent += run.cost_microusd
    return replace(run, cost_microusd=spent)


def chosen_model(settings: Settings, claude: str | None) -> Model | None:
    """Gemini with a key, or Claude through Claude Code. None if there is no key."""
    if claude is not None:
        return ClaudeCodeModel(claude, settings.agent_effort)
    return GeminiModel(settings) if settings.gemini_api_key else None


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the rules and the agent.")
    parser.add_argument("split", choices=["practice", "locked"])
    parser.add_argument("--release", help="needed for the locked cases, like v0.1")
    parser.add_argument(
        "--fresh", action="store_true", help="forget the cases that are done already"
    )
    parser.add_argument(
        "--claude-code",
        choices=list(PRICES),
        help="ask this Claude model through Claude Code, on your own subscription",
    )
    options = parser.parse_args()
    settings = Settings()
    model = chosen_model(settings, options.claude_code)
    if model is None:
        parser.error("set GEMINI_API_KEY first, or use --claude-code")
    prefix = "scores-claude-code" if options.claude_code else "scores"
    try:
        path = report_path(options.split, options.release, prefix=prefix)
    except (AlreadyScoredError, ValueError) as error:
        parser.error(str(error))
    effort = settings.agent_effort
    progress = Progress(
        progress_file(path.stem, model.name, effort, f"prompt{PROMPT_VERSION}"), Result
    )
    if options.fresh:
        progress.clear()
    try:
        results = score_split(options.split, model, settings, effort, progress=progress)
    except UnfinishedError as error:
        sys.exit(str(error))
    if not results.rows:
        parser.error("there are no test cases yet, so run `make data` first")
    report = write_report(results)
    path.parent.mkdir(exist_ok=True)
    path.write_text(report)
    progress.clear()
    print(report)
