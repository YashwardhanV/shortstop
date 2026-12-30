"""Scores the rules on the 60 practice cases. The agent has to beat this."""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from shortstop.causes import Cause, Part
from shortstop.config import Settings
from shortstop.models import AnswerComponent, AnswerKey
from shortstop.rules import explain
from shortstop.tools import Toolbox, open_toolbox

REPORT = Path("reports/rules-baseline.md")


@dataclass
class Score:
    """How many answers were right, wrong or left alone, by the case's main cause."""

    counts: Counter[tuple[Cause, str]] = field(default_factory=Counter)

    def add(self, main: Cause, causes: set[Cause], answer: list[Part] | None) -> None:
        if answer is None:
            outcome = "left"
        else:
            outcome = "right" if {p.cause for p in answer} == causes else "wrong"
        self.counts[main, outcome] += 1

    def count(self, outcome: str, main: Cause | None = None) -> int:
        return sum(
            number
            for (cause, result), number in self.counts.items()
            if result == outcome and main in (None, cause)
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


def score_practice_cases(tools: Toolbox, owner: Session) -> Score:
    """The rules see only the tools. The owner's login is used to mark the answers."""
    score = Score()
    practice = select(AnswerKey).where(AnswerKey.split == "practice")
    for answer in owner.scalars(practice.order_by(AnswerKey.case_id)):
        causes = owner.scalars(
            select(AnswerComponent.cause).where(
                AnswerComponent.case_id == answer.case_id
            )
        )
        expected = {Cause(cause) for cause in causes} or {Cause.UNKNOWN}
        score.add(Cause(answer.primary_cause), expected, explain(tools, answer.case_id))
    return score


def write_report(score: Score) -> str:
    rows = [
        f"| {cause} | {score.count('right', cause)} | {score.count('wrong', cause)} "
        f"| {score.count('left', cause)} |"
        for cause in Cause
    ]
    return "\n".join(
        [
            "# Rules baseline",
            "",
            f"On the {score.total} practice cases, three plain rules got "
            f"{score.right} right and {score.wrong} wrong, "
            f"and left {score.left} for the agent.",
            "",
            "| Main cause | Right | Wrong | Left for the agent |",
            "|---|---|---|---|",
            *rows,
            f"| **Total** | **{score.right}** | **{score.wrong}** | **{score.left}** |",
            "",
            "An answer is right only if it names every cause of the case. "
            "The 140 locked cases were not used.",
            "",
            "Made by `make baseline`. A test fails if this file is out of date.",
            "",
        ]
    )


def main() -> None:
    settings = Settings()
    engine = create_engine(settings.database_url)
    with open_toolbox(settings) as tools, Session(engine) as owner:
        score = score_practice_cases(tools, owner)
    if score.total == 0:
        raise SystemExit("There are no test cases yet. Run `make data` first.")
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(write_report(score))
    print(
        f"{score.right} right, {score.wrong} wrong, {score.left} left for the agent. "
        f"Saved to {REPORT}."
    )
