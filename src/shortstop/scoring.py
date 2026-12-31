"""Works out the scores and writes the report. No database and no model in here.

Three versions are compared on the same cases: the rules alone, the agent alone, and
the rules with the agent taking what they leave. One agent run per case is enough for
all three.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cached_property
from math import sqrt
from statistics import mean

from shortstop.causes import Cause

SAYS_UNKNOWN = frozenset({Cause.UNKNOWN})

RIGHT_TARGET = 0.85
WRONG_TARGET = 0.03
UNKNOWN_TARGET = 0.80


@dataclass(frozen=True)
class Attempt:
    """What the agent said about one case."""

    causes: frozenset[Cause]
    stop_reason: str
    detail: str | None
    cost_microusd: int
    duration_ms: int


@dataclass(frozen=True)
class Result:
    """One case, its right answer, and what the rules and the agent said."""

    case_id: str
    variant: str
    expected: frozenset[Cause]
    # None when the rules leave the case for the agent.
    rules: frozenset[Cause] | None
    agent: Attempt

    @property
    def together(self) -> frozenset[Cause]:
        return self.agent.causes if self.rules is None else self.rules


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
    """The plan's three measures for one way of answering."""

    right: Share
    # Named a cause, and it was not the full right answer.
    wrong: Share
    # Said UNKNOWN on the cases where UNKNOWN is the right answer.
    unknown: Share


def measure(
    rows: Sequence[Result], said: Callable[[Result], frozenset[Cause]]
) -> Version:
    unprovable = [row for row in rows if row.expected == SAYS_UNKNOWN]
    wrong = [row for row in rows if said(row) not in (SAYS_UNKNOWN, row.expected)]
    return Version(
        right=Share(sum(said(row) == row.expected for row in rows), len(rows)),
        wrong=Share(len(wrong), len(rows)),
        unknown=Share(
            sum(said(row) == SAYS_UNKNOWN for row in unprovable), len(unprovable)
        ),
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
        # Rules that say nothing have, in effect, said UNKNOWN.
        return measure(self.rows, lambda row: row.rules or SAYS_UNKNOWN)

    @cached_property
    def agent_only(self) -> Version:
        return measure(self.rows, lambda row: row.agent.causes)

    @cached_property
    def together(self) -> Version:
        return measure(self.rows, lambda row: row.together)

    @cached_property
    def reached(self) -> Version:
        """The agent on only the cases that the rules leave."""
        left = [row for row in self.rows if row.rules is None]
        return measure(left, lambda row: row.agent.causes)

    @property
    def targets_met(self) -> bool:
        return (
            self.reached.right.value >= RIGHT_TARGET
            and self.reached.wrong.value <= WRONG_TARGET
            and self.reached.unknown.value >= UNKNOWN_TARGET
        )

    @property
    def agent_beats_rules(self) -> bool:
        return self.together.right.count > self.rules_only.right.count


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
    reached = results.reached
    unreachable = sum(row.agent.stop_reason == "model_error" for row in rows)
    cost = sum(row.agent.cost_microusd for row in rows)
    lines = [
        f"# Scores on the {len(rows)} {results.split} cases",
        "",
        verdict(results),
        "",
        f"Model `{results.model}` at {results.effort} effort, prompt version "
        f"{results.prompt_version}.",
        "",
        *how_it_was_run(results.model),
        "## Do the agent's targets hold?",
        "",
        "These use only the cases that reach the agent, after the rules have taken "
        "the ones they can solve.",
        "",
        "| Measure | Score | Target | Met |",
        "|---|---|---|---|",
        f"| Right cause | {reached.right} | 85% or more "
        f"| {yes(reached.right.value >= RIGHT_TARGET)} |",
        f"| Confident but wrong | {reached.wrong} | 3% or less "
        f"| {yes(reached.wrong.value <= WRONG_TARGET)} |",
        f"| Says UNKNOWN when it should | {reached.unknown} | 80% or more "
        f"| {yes(reached.unknown.value >= UNKNOWN_TARGET)} |",
        "",
        "## Three versions compared",
        "",
        "| Version | Right cause | Confident but wrong | Says UNKNOWN when it should |",
        "|---|---|---|---|",
        version_row("Rules only", results.rules_only),
        version_row("Agent only", results.agent_only),
        version_row("Rules, then agent", results.together),
        "",
        "Rules that find nothing count as saying UNKNOWN, so they are right about "
        "every case that can't be explained.",
        "",
        "## Cost and time",
        "",
        f"On average {average(rows, 'duration_ms') / 1000:.1f} s per case, without "
        "waiting for a free key's limits. At the API's price it would be "
        f"${average(rows, 'cost_microusd') / 1_000_000:.4f} per case and "
        f"${cost / 1_000_000:.2f} for all {len(rows)}.",
        "",
    ]
    if unreachable:
        one = unreachable == 1
        cases = "1 case" if one else f"{unreachable} cases"
        lines += [
            f"**{cases} could not be scored fairly**, because the model's service "
            f"failed three times. {'It counts' if one else 'They count'} as UNKNOWN "
            "above.",
            "",
        ]
    lines += [
        "## What the agent got wrong",
        "",
        *failure_table(rows),
        "",
        "## How to read this",
        "",
        "- An answer is right only if it names every cause of the case.",
        "- “Likely” is a 95% range for the true rate. With this few cases it is wide.",
        "- The cases were invented by a program, so real ones may be harder.",
        "",
    ]
    return "\n".join(lines)


def verdict(results: Results) -> str:
    rules, together = results.rules_only, results.together
    if not results.agent_beats_rules:
        return (
            f"**The agent did not beat the rules.** With the agent, "
            f"{together.right.count} of {together.right.total} cases were right. "
            f"The rules alone got {rules.right.count}."
        )
    text = (
        f"**The agent beats the rules.** Adding it took the right answers from "
        f"{rules.right.count} to {together.right.count} of {together.right.total}"
    )
    extra = together.wrong.count - rules.wrong.count
    if extra > 0:
        text += f", but it also gave {extra} wrong answer{'s' if extra > 1 else ''}"
    return text + "."


def version_row(name: str, version: Version) -> str:
    return f"| {name} | {version.right} | {version.wrong} | {version.unknown} |"


def yes(met: bool) -> str:
    return "Yes" if met else "**No**"


def average(rows: Sequence[Result], name: str) -> float:
    return mean(getattr(row.agent, name) for row in rows) if rows else 0.0


def failure_table(rows: Sequence[Result]) -> list[str]:
    failures = [row for row in rows if row.agent.causes != row.expected]
    if not failures:
        return ["Nothing. Every case was right."]
    return [
        "| Case | Kind | Right answer | Agent's answer | Why |",
        "|---|---|---|---|---|",
        *(
            f"| {row.case_id} | {row.variant} | {names(row.expected)} "
            f"| {names(row.agent.causes)} | {one_line(why(row))} |"
            for row in sorted(failures, key=lambda row: (row.variant, row.case_id))
        ),
    ]


def why(row: Result) -> str:
    agent = row.agent
    if agent.stop_reason != "answered":
        reasons = {
            "rejected": "The check rejected its answer",
            "no_answer": "It never gave an answer",
            "out_of_time": "It ran out of time",
            "out_of_budget": "It reached the cost limit",
            "model_error": "The model's service failed",
        }
        reason = reasons[agent.stop_reason]
        return f"{reason}: {agent.detail}" if agent.detail else reason
    note = f" ({agent.detail})" if agent.detail else ""
    if agent.causes == SAYS_UNKNOWN:
        return f"Said UNKNOWN when the records prove a cause{note}"
    if row.expected == SAYS_UNKNOWN:
        return f"Named a cause that the records don't prove{note}"
    if agent.causes < row.expected:
        return f"Found only some of the causes{note}"
    return f"Named the wrong cause{note}"


def names(causes: frozenset[Cause]) -> str:
    return ", ".join(sorted(causes))


def how_it_was_run(model: str) -> list[str]:
    """What a reader has to know before comparing this report with another one."""
    if "Claude Code" not in model:
        return []
    return [
        "**Run through Claude Code**, on a personal subscription. Claude had no tools, "
        "no settings and an empty folder, so it saw only what any other model would "
        "see. Others answer by calling tools, and Claude wrote the same choices as "
        "JSON, so a comparison with them isn't exact.",
        "",
    ]


def one_line(text: str) -> str:
    """Some of this text began with the model.

    It must not break the table, or add a link or a picture to the page.
    """
    return " ".join(text.translate(str.maketrans("|[]<>`", "/()‹›'")).split())
