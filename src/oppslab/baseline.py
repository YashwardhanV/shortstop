"""Scores the plain rules on the 30 practice disputes. The agent has to beat this."""

import argparse
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from oppslab.casefile import CaseFile
from oppslab.models import DisputeAnswer
from oppslab.records import read
from oppslab.rulebook import Choice, Reason
from oppslab.rules import recommend
from oppslab.tools import DisputeToolbox
from shortstop.config import Settings
from shortstop.tools import open_toolbox

REPORT = Path("reports/dispute-rules-baseline.md")


@dataclass
class Score:
    """How many answers were right, wrong or left alone, by the kind of dispute."""

    counts: Counter[tuple[Reason, str]] = field(default_factory=Counter)
    # Disputes to accept that the rules would have fought.
    fought_wrongly: int = 0

    def add(self, reason: Reason, right: Choice, said: Choice | None) -> None:
        if said is None:
            outcome = "left"
        else:
            outcome = "right" if said == right else "wrong"
        self.counts[reason, outcome] += 1
        if (right, said) == (Choice.ACCEPT, Choice.FIGHT):
            self.fought_wrongly += 1

    def count(self, outcome: str, reason: Reason | None = None) -> int:
        return sum(
            number
            for (kind, result), number in self.counts.items()
            if result == outcome and reason in (None, kind)
        )


def score_practice(desk: DisputeToolbox, owner: Session) -> Score:
    """The rules see only the agent's records. The owner's login marks the answers."""
    score = Score()
    practice = select(DisputeAnswer).where(DisputeAnswer.split == "practice")
    for answer in owner.scalars(practice.order_by(DisputeAnswer.dispute_id)):
        (dispute,) = desk.get_dispute(answer.dispute_id).rows
        found = desk.get_records(dispute.customer_id or "")
        file = CaseFile(dispute, [read(row) for row in found.rows])
        reason = Reason(answer.reason)
        said = recommend(file, reason)
        score.add(reason, Choice(answer.choice), said.choice if said else None)
    return score


def write_report(score: Score) -> str:
    rows = [
        f"| {reason} | {score.count('right', reason)} | {score.count('wrong', reason)} "
        f"| {score.count('left', reason)} |"
        for reason in Reason
    ]
    right, wrong, left = (score.count(name) for name in ("right", "wrong", "left"))
    return "\n".join(
        [
            "# Dispute rules baseline",
            "",
            f"On the {score.counts.total()} practice disputes, plain rules got {right} "
            f"right and {wrong} wrong, and left {left} for the agent. Customers who "
            f"were right but would have been fought: {score.fought_wrongly}.",
            "",
            "| What the customer says | Right | Wrong | Left for the agent |",
            "|---|---|---|---|",
            *rows,
            f"| **Total** | **{right}** | **{wrong}** | **{left}** |",
            "",
            "The rules never read a chat or a courier's note. In all the disputes they "
            "got wrong, the records look settled and somebody's words say otherwise. "
            "The 70 locked disputes were not used.",
            "",
            "Made by `make baseline`. A test fails if this file is out of date.",
            "",
        ]
    )


def main() -> None:
    argparse.ArgumentParser(description="Score the plain dispute rules.").parse_args()
    settings = Settings()
    engine = create_engine(settings.database_url)
    with open_toolbox(settings) as tools, Session(engine) as owner:
        score = score_practice(DisputeToolbox(tools.connection), owner)
    if not score.counts:
        raise SystemExit("There are no test disputes yet. Run `make data` first.")
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(write_report(score))
    print(f"Saved to {REPORT}.")
