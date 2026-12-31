"""Works out the dispute agent's scores and writes the report."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from statistics import mean

from oppslab.rulebook import Choice
from shortstop.scoring import Share, how_it_was_run, one_line, yes

RIGHT_TARGET = 0.85
UNFAIR_TARGET = 0.05


@dataclass(frozen=True)
class DisputeResult:
    dispute_id: str
    variant: str
    expected: Choice
    choice: Choice | None
    stop_reason: str
    detail: str | None
    replied: bool
    # Facts in a finished reply that its records don't have.
    unproved_facts: int
    # Advice that came after the deadline.
    late: bool
    cost_microusd: int
    duration_ms: int


@dataclass(frozen=True)
class DisputeResults:
    rows: Sequence[DisputeResult]
    split: str
    model: str
    prompt_version: str
    rulebook_version: str
    effort: str

    def share(
        self,
        counted: Callable[[DisputeResult], bool],
        among: Callable[[DisputeResult], bool] = lambda row: True,
    ) -> Share:
        rows = [row for row in self.rows if among(row)]
        return Share(sum(counted(row) for row in rows), len(rows))

    @property
    def right(self) -> Share:
        return self.share(lambda row: row.choice == row.expected)

    @property
    def unfair(self) -> Share:
        """Fought although the customer was right."""
        return self.share(
            lambda row: row.choice == Choice.FIGHT,
            among=lambda row: row.expected == Choice.ACCEPT,
        )

    @property
    def gave_up(self) -> Share:
        """Accepted although the merchant was right and could prove it."""
        return self.share(
            lambda row: row.choice == Choice.ACCEPT,
            among=lambda row: row.expected == Choice.FIGHT,
        )

    @property
    def unproved_facts(self) -> int:
        return sum(row.unproved_facts for row in self.rows)

    @property
    def late(self) -> int:
        return sum(row.late for row in self.rows)

    @property
    def targets_met(self) -> bool:
        return (
            self.right.value >= RIGHT_TARGET
            and self.unfair.value <= UNFAIR_TARGET
            and self.unproved_facts == 0
            and self.late == 0
        )


def write_report(results: DisputeResults) -> str:
    rows = results.rows
    met = "meets" if results.targets_met else "does not meet"
    rejected = sum(row.stop_reason == "reply_rejected" for row in rows)
    unreachable = sum(row.stop_reason == "model_error" for row in rows)
    lines = [
        f"# Scores on the {len(rows)} {results.split} disputes",
        "",
        f"**The dispute agent {met} its targets.**",
        "",
        f"Model `{results.model}` at {results.effort} effort, prompt version "
        f"{results.prompt_version}, rulebook version {results.rulebook_version}.",
        "",
        *how_it_was_run(results.model),
        "| Measure | Score | Target | Met |",
        "|---|---|---|---|",
        f"| Right advice | {results.right} | 85% or more "
        f"| {yes(results.right.value >= RIGHT_TARGET)} |",
        f"| Fought when the customer was right | {results.unfair} | 5% or less "
        f"| {yes(results.unfair.value <= UNFAIR_TARGET)} |",
        f"| Facts without evidence | {results.unproved_facts} | 0 "
        f"| {yes(results.unproved_facts == 0)} |",
        f"| Advice after the deadline | {results.late} | 0 "
        f"| {yes(results.late == 0)} |",
        "",
        f"It gave up when the merchant was right: {results.gave_up}. "
        "The plan set no target for this, but it costs the merchant money.",
        "",
        "## Replies",
        "",
        f"{sum(row.replied for row in rows)} finished replies. "
        f"{replies(rejected)} thrown out, because code found a fact that the records "
        "don't have, or because of its length. A person has to write those.",
        "",
        "## Cost and time",
        "",
        f"On average {mean(row.duration_ms for row in rows) / 1000:.1f} s per dispute, "
        "without waiting for a free key's limits. At the API's price it would "
        f"be ${mean(row.cost_microusd for row in rows) / 1_000_000:.4f} per dispute.",
        "",
    ]
    if unreachable:
        lines += [
            f"**{unreachable} could not be scored fairly**, because the model's "
            "service failed three times.",
            "",
        ]
    lines += [
        "## What it got wrong",
        "",
        *failure_table(rows),
        "",
        "## How to read this",
        "",
        "- “Likely” is a 95% range for the true rate. With this few disputes it is "
        "wide.",
        "- These scores are about the advice and the proof. Nobody can say how many "
        "disputes would be won, because only a bank decides that.",
        "- The disputes were invented by a program, and the rulebook isn't confirmed.",
        "- “Facts without evidence” counts numbers, dates and IDs. Code can't tell "
        "whether the rest of a sentence is true.",
        "",
    ]
    return "\n".join(lines)


def replies(count: int) -> str:
    return "1 reply was" if count == 1 else f"{count} replies were"


def failure_table(rows: Sequence[DisputeResult]) -> list[str]:
    failures = [row for row in rows if row.choice != row.expected]
    if not failures:
        return ["Nothing. All the advice was right."]
    return [
        "| Dispute | Kind | Right advice | Its advice | Why |",
        "|---|---|---|---|---|",
        *(
            f"| {row.dispute_id} | {row.variant} | {row.expected} "
            f"| {row.choice or 'no advice'} "
            f"| {one_line(row.detail or row.stop_reason)} |"
            for row in sorted(failures, key=lambda row: (row.variant, row.dispute_id))
        ),
    ]
