"""Runs the dispute agent on every dispute of a split, then saves the report."""

import argparse
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from oppslab.agent import PROMPT_VERSION, DisputeRun, handle_dispute, opening
from oppslab.facts import unproved_facts
from oppslab.models import Dispute, DisputeAnswer, DisputeRunRecord
from oppslab.rulebook import load_rulebook
from oppslab.scoring import DisputeResult, DisputeResults, write_report
from oppslab.testdata import Choice
from oppslab.tools import DisputeToolbox
from shortstop.claude import ClaudeModel
from shortstop.config import Settings
from shortstop.investigator import Model
from shortstop.score_run import WAITS, AlreadyScoredError, report_path
from shortstop.tools import open_toolbox


def save(session: Session, run: DisputeRun) -> UUID:
    """Save a run with every step. The caller commits."""
    run_id = uuid4()
    values = {name: getattr(run, name) for name in run.__dataclass_fields__}
    values["steps"] = [asdict(step) for step in run.steps]
    session.add(DisputeRunRecord(id=run_id, **values))
    session.flush()
    return run_id


def score_disputes(
    split: str,
    model: Model,
    settings: Settings,
    effort: str,
    *,
    workers: int = 4,
    wait: Callable[[float], None] = time.sleep,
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

    pool = ThreadPoolExecutor(workers)
    try:
        rows = list(pool.map(score, ids))
    finally:
        # After a bug, don't pay for the disputes that haven't started.
        pool.shutdown(cancel_futures=True)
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
    options = parser.parse_args()
    settings = Settings()
    if settings.anthropic_api_key is None:
        parser.error("set ANTHROPIC_API_KEY first")
    try:
        path = report_path(options.split, options.release, prefix="disputes")
    except (AlreadyScoredError, ValueError) as error:
        parser.error(str(error))
    results = score_disputes(
        options.split, ClaudeModel(settings), settings, settings.agent_effort
    )
    if not results.rows:
        parser.error("there are no disputes yet, so run `make data` first")
    report = write_report(results)
    path.parent.mkdir(exist_ok=True)
    path.write_text(report)
    print(report)
