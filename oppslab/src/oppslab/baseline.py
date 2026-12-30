"""Scores the rules on the 30 practice cases. The agent has to beat this."""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from oppslab.casefile import open_records, read_case
from oppslab.config import Settings
from oppslab.models import DisputeAnswer, Recommendation
from oppslab.prepare import Prepared, prepare
from oppslab.rulebook import Reason
from oppslab.rules import recommend

REPORT = Path("reports/rules-baseline.md")


@dataclass
class Score:
    """How many answers were right, wrong or left alone, by the kind of dispute."""

    counts: Counter[tuple[Reason, str]] = field(default_factory=Counter)
    # Cases to accept that the rules would have fought.
    fought_wrongly: int = 0

    def add(
        self, reason: Reason, right: Recommendation, said: Recommendation | None
    ) -> None:
        if said is None:
            outcome = "left"
        else:
            outcome = "right" if said == right else "wrong"
        self.counts[reason, outcome] += 1
        if (right, said) == (Recommendation.ACCEPT, Recommendation.FIGHT):
            self.fought_wrongly += 1

    def count(self, outcome: str, reason: Reason | None = None) -> int:
        return sum(
            number
            for (kind, result), number in self.counts.items()
            if result == outcome and reason in (None, kind)
        )

    @property
    def right(self) -> int:
        return self.count("right")

    @property
    def wrong(self) -> int:
        return self.count("wrong")

    @property
    def left(self) -> int:
        return self.count("left")

    @property
    def total(self) -> int:
        return self.counts.total()


def score_practice_cases(records: Session, owner: Session) -> Score:
    """The rules see only the agent's records. The owner's login marks the answers."""
    score = Score()
    practice = select(DisputeAnswer).where(DisputeAnswer.split == "practice")
    for answer in owner.scalars(practice.order_by(DisputeAnswer.dispute_id)):
        file = read_case(records, answer.dispute_id)
        # As if each dispute were answered the moment it was raised.
        prepared = prepare(file, file.dispute.created_at)
        said = None
        if isinstance(prepared, Prepared):
            said = recommend(file, prepared.rule.reason)
        score.add(
            Reason(answer.reason),
            Recommendation(answer.recommendation),
            said.recommendation if said else None,
        )
    return score


def write_report(score: Score) -> str:
    rows = [
        f"| {reason} | {score.count('right', reason)} | {score.count('wrong', reason)} "
        f"| {score.count('left', reason)} |"
        for reason in Reason
    ]
    return "\n".join(
        [
            "# Rules baseline",
            "",
            f"On the {score.total} practice cases, plain rules got {score.right} right "
            f"and {score.wrong} wrong, and left {score.left} for the agent. Customers "
            f"who were right but would have been fought: {score.fought_wrongly}.",
            "",
            "| What the customer says | Right | Wrong | Left for the agent |",
            "|---|---|---|---|",
            *rows,
            f"| **Total** | **{score.right}** | **{score.wrong}** | **{score.left}** |",
            "",
            "The rules never read a chat. The 70 locked cases were not used.",
            "",
            "Made by `make baseline`. A test fails if this file is out of date.",
            "",
        ]
    )


def main() -> None:
    settings = Settings()
    engine = create_engine(settings.database_url)
    with open_records(settings) as records, Session(engine) as owner:
        score = score_practice_cases(records, owner)
    if score.total == 0:
        raise SystemExit("There are no test cases yet. Run `make data` first.")
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(write_report(score))
    print(
        f"{score.right} right, {score.wrong} wrong, {score.left} left for the agent. "
        f"Saved to {REPORT}."
    )
