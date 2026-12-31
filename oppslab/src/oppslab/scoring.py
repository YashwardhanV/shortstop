"""Works out the scores and writes the report. No database and no model in here.

Three versions are compared on the same cases: the rules alone, the agent alone, and
the rules with the agent taking what they leave. One review per case is enough for all
three.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cached_property
from math import sqrt
from statistics import mean

from oppslab.models import Recommendation

RIGHT_TARGET = 0.85
FOUGHT_TARGET = 0.05


@dataclass(frozen=True)
class Attempt:
    """What the agent said about one case."""

    recommendation: Recommendation | None
    stop_reason: str
    detail: str | None
    has_draft: bool
    draft_problem: str | None
    corrections: int
    cost_microusd: int
    duration_ms: int


@dataclass(frozen=True)
class Result:
    """One case, its right answer, and what the rules and the agent said."""

    dispute_id: str
    variant: str
    expected: Recommendation
    # None when the rules leave the case for the agent.
    rules: Recommendation | None
    agent: Attempt


@dataclass(frozen=True)
class Share:
    """How many out of how many."""

    count: int
    total: int

    @property
    def value(self) -> float:
        return self.count / self.total if self.total else 0.0

    def __str__(self) -> str:
        if not self.total:
            return "no cases"
        low, high = likely_range(self.count, self.total)
        return (
            f"{self.count} of {self.total} ({self.value:.0%}), likely {low}% to {high}%"
        )


@dataclass(frozen=True)
class Version:
    right: Share
    # Said FIGHT, out of the cases where the customer was right.
    fought_wrongly: Share


def measure(
    rows: Sequence[Result], said: Callable[[Result], Recommendation | None]
) -> Version:
    customer_right = [row for row in rows if row.expected == Recommendation.ACCEPT]
    fought = sum(said(row) == Recommendation.FIGHT for row in customer_right)
    return Version(
        right=Share(sum(said(row) == row.expected for row in rows), len(rows)),
        fought_wrongly=Share(fought, len(customer_right)),
    )


@dataclass(frozen=True)
class Results:
    rows: Sequence[Result]
    split: str
    model: str
    prompt_version: str
    effort: str

    @cached_property
    def rules_only(self) -> Version:
        return measure(self.rows, lambda row: row.rules)

    @cached_property
    def agent_only(self) -> Version:
        return measure(self.rows, lambda row: row.agent.recommendation)

    @cached_property
    def together(self) -> Version:
        return measure(self.rows, lambda row: row.rules or row.agent.recommendation)

    @cached_property
    def drafts(self) -> Share:
        fights = [
            r.agent for r in self.rows if r.agent.recommendation == Recommendation.FIGHT
        ]
        return Share(sum(agent.has_draft for agent in fights), len(fights))


def likely_range(count: int, total: int) -> tuple[int, int]:
    """Where the true rate probably lies, in percent. Wilson's 95% interval."""
    z = 1.96
    rate = count / total
    middle = rate + z * z / (2 * total)
    spread = z * sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
    scale = 1 + z * z / total
    low, high = (middle - spread) / scale, (middle + spread) / scale
    return round(max(low, 0) * 100), round(min(high, 1) * 100)


# --- The report ---------------------------------------------------------------------


def write_report(results: Results) -> str:
    rows = results.rows
    agent = results.agent_only
    unreachable = sum(row.agent.stop_reason == "model_error" for row in rows)
    corrected = sum(row.agent.corrections > 0 for row in rows)
    cost = sum(row.agent.cost_microusd for row in rows)
    lines = [
        f"# Scores on the {len(rows)} {results.split} disputes",
        "",
        verdict(results),
        "",
        f"Model `{results.model}` at {results.effort} effort, prompt version "
        f"{results.prompt_version}.",
        "",
        "## Does the agent meet its targets?",
        "",
        "| Measure | Score | Target | Met |",
        "|---|---|---|---|",
        f"| Right recommendation | {agent.right} | 85% or more "
        f"| {yes(agent.right.value >= RIGHT_TARGET)} |",
        f"| Fought when the customer was right | {agent.fought_wrongly} | 5% or less "
        f"| {yes(agent.fought_wrongly.value <= FOUGHT_TARGET)} |",
        "",
        "The other two targets, no facts without evidence and no missed deadlines, are "
        "kept by code and not by the model. A draft with an unproved figure or an "
        "uncited sentence is thrown away, and nothing starts after the deadline.",
        "",
        "## Three versions compared",
        "",
        "| Version | Right recommendation | Fought when the customer was right |",
        "|---|---|---|",
        version_row("Rules only", results.rules_only),
        version_row("Agent only", results.agent_only),
        version_row("Rules, then agent", results.together),
        "",
        "Giving no answer counts as not right.",
        "",
        "## Drafts, cost and time",
        "",
        f"- Usable drafts, when it said FIGHT: {results.drafts}.",
        f"- Cases where an answer had to be sent back once: {corrected}.",
        f"- On average ${average(rows, 'cost_microusd') / 1_000_000:.4f} and "
        f"{average(rows, 'duration_ms') / 1000:.1f} s per case. All {len(rows)} cost "
        f"${cost / 1_000_000:.2f}.",
        "",
    ]
    if unreachable:
        cases = "1 case" if unreachable == 1 else f"{unreachable} cases"
        lines += [
            f"**{cases} could not be scored fairly**, because the model's service "
            "failed three times. That counts as no answer above.",
            "",
        ]
    lines += [
        "## What the agent got wrong",
        "",
        *failure_table(rows),
        "",
        "## How to read this",
        "",
        "- “Likely” is a 95% range for the true rate. With this few cases it is wide.",
        "- The cases, the right answers and the instructions to the model all have the "
        "same author, so real disputes will be harder.",
        "- This scores the advice. It says nothing about what a bank would decide.",
        "",
    ]
    return "\n".join(lines)


def verdict(results: Results) -> str:
    rules, agent = results.rules_only.right, results.agent_only.right
    if agent.count <= rules.count:
        return (
            f"**The agent did not beat the rules.** It got {agent.count} of "
            f"{agent.total} right. The rules alone got {rules.count}."
        )
    return (
        f"**The agent beats the rules.** It got {agent.count} of {agent.total} right. "
        f"The rules alone got {rules.count}."
    )


def version_row(name: str, version: Version) -> str:
    return f"| {name} | {version.right} | {version.fought_wrongly} |"


def yes(met: bool) -> str:
    return "Yes" if met else "**No**"


def average(rows: Sequence[Result], name: str) -> float:
    return mean(getattr(row.agent, name) for row in rows) if rows else 0.0


def failure_table(rows: Sequence[Result]) -> list[str]:
    failures = [
        row
        for row in rows
        if row.agent.recommendation != row.expected or row.agent.draft_problem
    ]
    if not failures:
        return ["Nothing. Every case was right and every draft was usable."]
    return [
        "| Dispute | Kind | Right answer | What happened |",
        "|---|---|---|---|",
        *(
            f"| {row.dispute_id} | {row.variant} | {row.expected} "
            f"| {one_line(what_happened(row.agent))} |"
            for row in sorted(failures, key=lambda row: (row.variant, row.dispute_id))
        ),
    ]


def what_happened(agent: Attempt) -> str:
    if agent.recommendation is None:
        return ": ".join(filter(None, ("No answer", agent.stop_reason, agent.detail)))
    said = f"Said {agent.recommendation}"
    return f"{said}. No draft: {agent.draft_problem}" if agent.draft_problem else said


def one_line(text: str) -> str:
    """Some of this text began with the model, so it must not break the table."""
    return " ".join(text.replace("|", "/").split())
