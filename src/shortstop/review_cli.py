"""Where a person sees what is waiting, and approves or rejects it."""

import argparse
import getpass
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from shortstop.approvals import ApprovalError, approve, reject, review
from shortstop.config import Settings
from shortstop.models import Proposal, ProposalState
from shortstop.progress import State


def main(arguments: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Review actions that need a person.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show everything that is waiting")
    yes = commands.add_parser("approve", help="approve exactly what was shown")
    yes.add_argument("proposal_id", type=UUID)
    yes.add_argument("code", help="the code shown with the action")
    no = commands.add_parser("reject", help="turn an action down")
    no.add_argument("proposal_id", type=UUID)
    no.add_argument("reason")
    options = parser.parse_args(arguments)

    engine = create_engine(Settings().database_url)
    by, at = getpass.getuser(), datetime.now(UTC)
    try:
        if options.command == "approve":
            approve(engine, options.proposal_id, options.code, by, at)
            print("Approved for 30 minutes.")
        elif options.command == "reject":
            reject(engine, options.proposal_id, by, options.reason, at)
            print("Rejected.")
        else:
            with Session(engine) as session:
                waiting = session.scalars(
                    select(Proposal.id)
                    .join(ProposalState)
                    .where(ProposalState.state == State.HELD)
                    .order_by(Proposal.created_at)
                ).all()
                for proposal_id in waiting:
                    print(review(session, proposal_id), end="\n\n")
                print(f"{len(waiting)} waiting.")
    except ApprovalError as error:
        sys.exit(f"Not done: {error}.")
    finally:
        engine.dispose()
