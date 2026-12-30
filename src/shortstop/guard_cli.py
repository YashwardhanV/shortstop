"""The kill switch, and the guard's answer to a saved investigation."""

import argparse
import getpass
from collections.abc import Sequence
from datetime import UTC
from uuid import UUID

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from shortstop.config import Settings
from shortstop.guard import decide, set_switch
from shortstop.models import GuardSwitch, Proposal
from shortstop.money import paise_to_rupees
from shortstop.proposals import propose


def main(arguments: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Control the guard.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="is the kill switch on?")
    for name, about in [
        ("stop", "block every action from now on"),
        ("start", "let the guard decide again"),
    ]:
        commands.add_parser(name, help=about).add_argument("reason")
    check = commands.add_parser("check", help="put a saved investigation to the guard")
    check.add_argument("investigation_id", type=UUID)
    options = parser.parse_args(arguments)

    engine = create_engine(Settings().database_url)
    try:
        if options.command in ("stop", "start"):
            set_switch(
                engine,
                stopped=options.command == "stop",
                reason=options.reason,
                by=getpass.getuser(),
            )
        if options.command == "check":
            with Session(engine) as session, session.begin():
                ids = propose(session, options.investigation_id)
            for proposal_id in ids:
                decision = decide(engine, proposal_id)
                with Session(engine) as session:
                    proposal = session.get_one(Proposal, proposal_id)
                    print(
                        f"{decision.outcome}: {proposal.action} "
                        f"₹{paise_to_rupees(proposal.amount_paise)} "
                        f"[{decision.rule}] {decision.reason}"
                    )
            return
        with Session(engine) as session:
            switch = session.scalars(select(GuardSwitch)).one()
            state = "STOPPED" if switch.stopped else "Running"
            changed_at = switch.changed_at.astimezone(UTC)
            print(
                f"{state}: {switch.reason} "
                f"({switch.changed_by}, {changed_at:%Y-%m-%d %H:%M} UTC)"
            )
    finally:
        engine.dispose()
