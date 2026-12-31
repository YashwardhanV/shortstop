"""Runs the dispute agent on every dispute of a split, then saves the report."""

import argparse
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from oppslab.agent import PROMPT_VERSION, handle_dispute, opening
from oppslab.facts import unproved_facts
from oppslab.models import Dispute, DisputeAnswer
from oppslab.pipeline import save
from oppslab.rulebook import Choice, load_rulebook
from oppslab.scoring import DisputeResult, DisputeResults, write_report
from oppslab.tools import DisputeToolbox
from shortstop.claude_code import PRICES
from shortstop.config import Settings
from shortstop.investigator import Model
from shortstop.resume import Progress, UnfinishedError, progress_file, score_all
from shortstop.score_run import (
    WAITS,
    AlreadyScoredError,
    chosen_model,
    report_path,
)
from shortstop.tools import open_toolbox


def score_disputes(
    split: str,
    model: Model,
    settings: Settings,
    effort: str,
    *,
    workers: int = 1,
    wait: Callable[[float], None] = time.sleep,
    progress: Progress[DisputeResult] | None = None,
) -> DisputeResults:
    engine = create_engine(settings.database_url)
    with Session(engine) as owner:
        ids = owner.scalars(
            select(DisputeAnswer.dispute_id)
            .where(DisputeAnswer.split == split)
            .order_by(DisputeAnswer.dispute_id)
        ).all()

    def score(dispute_id: str) -> DisputeResult:
        return score_dispute(dispute_id, model, settings, engine, wait)

    try:
        rows = score_all(
            ids, score, lambda row: row.stop_reason != "model_error", progress, workers
        )
    finally:
        engine.dispose()
    return DisputeResults(
        rows, split, model.name, PROMPT_VERSION, load_rulebook().version, effort
    )


def score_dispute(
    dispute_id: str,
    model: Model,
    settings: Settings,
    engine: Engine,
    wait: Callable[[float], None],
) -> DisputeResult:
    with Session(engine) as owner:
        dispute = owner.get_one(Dispute, dispute_id)
        answer = owner.get_one(DisputeAnswer, dispute_id)
    # As if the merchant looked at it an hour after it was raised.
    now = dispute.created_at + timedelta(hours=1)
    with open_toolbox(settings) as tools:
        desk = DisputeToolbox(tools.connection)
        run = handle_dispute(dispute_id, model, desk, now=now)
        spent = run.cost_microusd
        for seconds in WAITS:
            if run.stop_reason != "model_error":
                break
            wait(seconds)
            run = handle_dispute(dispute_id, model, desk, now=now)
            spent += run.cost_microusd
        (row,) = desk.get_dispute(dispute_id).rows
        records = desk.get_records(dispute.customer_id or "").rows
    run = replace(run, cost_microusd=spent)
    with Session(engine) as owner, owner.begin():
        save(owner, run)
    finished = now + timedelta(milliseconds=run.duration_ms)
    return DisputeResult(
        dispute_id=dispute_id,
        variant=answer.variant,
        expected=Choice(answer.choice),
        choice=run.choice,
        stop_reason=run.stop_reason,
        detail=run.detail,
        replied=run.reply is not None,
        # Checked again from the finished text, as the bank would get it.
        unproved_facts=len(
            unproved_facts(run.reply, opening(dispute_id), records, row)
            if run.reply
            else []
        ),
        late=run.choice is not None and finished >= dispute.respond_by,
        cost_microusd=run.cost_microusd,
        duration_ms=run.duration_ms,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the dispute agent.")
    parser.add_argument("split", choices=["practice", "locked"])
    parser.add_argument("--release", help="needed for the locked ones, like v2.0")
    parser.add_argument(
        "--fresh", action="store_true", help="forget the disputes that are done already"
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
    prefix = "disputes-claude-code" if options.claude_code else "disputes"
    try:
        path = report_path(options.split, options.release, prefix=prefix)
    except (AlreadyScoredError, ValueError) as error:
        parser.error(str(error))
    effort = settings.agent_effort
    versions = f"prompt{PROMPT_VERSION}", f"rules{load_rulebook().version}"
    progress = Progress(
        progress_file(path.stem, model.name, effort, *versions), DisputeResult
    )
    if options.fresh:
        progress.clear()
    try:
        results = score_disputes(
            options.split, model, settings, effort, progress=progress
        )
    except UnfinishedError as error:
        sys.exit(str(error))
    if not results.rows:
        parser.error("there are no disputes yet, so run `make data` first")
    report = write_report(results)
    path.parent.mkdir(exist_ok=True)
    path.write_text(report)
    progress.clear()
    print(report)
