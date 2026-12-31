"""Takes a dispute from the agent to the guard.

It stops there. A person approves every answer, and only `oppslab-submit` sends one.
"""

import argparse
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import Engine, create_engine, exists, select
from sqlalchemy.orm import Session

from oppslab.agent import DisputeRun, handle_dispute
from oppslab.models import Dispute, DisputeAnswer, DisputeRunRecord
from oppslab.propose import propose_answer
from oppslab.tools import DisputeToolbox
from shortstop.answers import LockedCaseError
from shortstop.config import Settings
from shortstop.guard import Outcome, decide
from shortstop.investigator import Model, OutOfQuotaError
from shortstop.modes import HOW, add_mode, chosen_model
from shortstop.tools import open_toolbox


@dataclass(frozen=True)
class Ended:
    run: DisputeRun
    proposal_id: UUID | None
    # What the guard said. None when there was nothing to propose.
    outcome: Outcome | None


def save(session: Session, run: DisputeRun) -> UUID:
    """Save a run with every step. The caller commits."""
    run_id = uuid4()
    values = {name: getattr(run, name) for name in run.__dataclass_fields__}
    values["steps"] = [asdict(step) for step in run.steps]
    session.add(DisputeRunRecord(id=run_id, **values))
    session.flush()
    return run_id


def answer(
    engine: Engine,
    desk: DisputeToolbox,
    model: Model,
    dispute_id: str,
    now: datetime,
) -> Ended:
    with Session(engine) as session:
        key = session.get(DisputeAnswer, dispute_id)
    if key is not None and key.split == "locked":
        raise LockedCaseError(f"{dispute_id} is locked for final scoring")
    run = handle_dispute(dispute_id, model, desk, now=now)
    with Session(engine) as session, session.begin():
        proposal_id = propose_answer(session, save(session, run), now)
    if proposal_id is None:
        return Ended(run, None, None)
    decision = decide(engine, proposal_id, now=lambda: now)
    return Ended(run, proposal_id, decision.outcome)


def new_disputes(engine: Engine, now: datetime) -> list[str]:
    """Open disputes that nobody has looked at, the most urgent first."""
    looked_at = (
        exists()
        .where(DisputeRunRecord.dispute_id == Dispute.id)
        .where(DisputeRunRecord.stop_reason != "model_error")
    )
    locked = (
        exists()
        .where(DisputeAnswer.dispute_id == Dispute.id)
        .where(DisputeAnswer.split == "locked")
    )
    with Session(engine) as session:
        return list(
            session.scalars(
                select(Dispute.id)
                .where(Dispute.status == "open", Dispute.respond_by > now)
                .where(~looked_at, ~locked)
                .order_by(Dispute.respond_by, Dispute.id)
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Advise on disputes and put the answers to the guard. Without "
        "dispute IDs, it takes every new one."
    )
    parser.add_argument("dispute_ids", nargs="*")
    add_mode(parser)
    options = parser.parse_args()
    settings = Settings()
    model = chosen_model(settings, options.claude_code)
    if model is None:
        parser.error(HOW)
    engine = create_engine(settings.database_url)
    try:
        with open_toolbox(settings) as tools:
            desk = DisputeToolbox(tools.connection)
            for dispute_id in options.dispute_ids or new_disputes(
                engine, datetime.now(UTC)
            ):
                ended = answer(engine, desk, model, dispute_id, datetime.now(UTC))
                said = ended.run.choice or f"no advice, {ended.run.stop_reason}"
                print(
                    f"{dispute_id}: {said} -> {ended.outcome or 'nothing to approve'}",
                    flush=True,
                )
    except OutOfQuotaError as error:
        sys.exit(f"{error} The disputes that are left will be taken next time.")
    finally:
        engine.dispose()
