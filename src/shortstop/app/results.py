"""Reads the numbers for the results screen out of the saved reports."""

import re
from dataclasses import dataclass
from pathlib import Path

REPORTS = Path(__file__).parents[3] / "reports"


@dataclass(frozen=True)
class WorstCaseRow:
    name: str
    worked: int
    total: int
    lost: str


@dataclass(frozen=True)
class SavedScore:
    title: str
    final: bool
    text: str


@dataclass(frozen=True)
class FinalNumbers:
    right: str
    wrong: str
    advice: str


def final_numbers(folder: Path = REPORTS) -> FinalNumbers:
    """The headline of both agents, read from their reports on locked cases."""

    def final(prefix: str) -> list[list[dict[str, str]]]:
        return tables(next(s.text for s in saved_scores(prefix, folder) if s.final))

    def short(cell: str) -> str:
        return "{} of {}".format(*numbers(cell))

    versions = {row["Version"]: row for row in final("scores")[1]}
    whole = versions["Rules, then agent"]
    advice = {row["Measure"]: row["Score"] for row in final("disputes")[0]}
    return FinalNumbers(
        right=short(whole["Right cause"]),
        wrong=short(whole["Confident but wrong"]),
        advice=short(advice["Right advice"]),
    )


def report(name: str) -> str:
    return (REPORTS / name).read_text()


def pieces(text: str) -> list[str | list[dict[str, str]]]:
    """A report cut into words and tables, to go inside a screen.

    It loses its title and gets smaller headings. Tables are kept apart, because on a
    phone they have to scroll by themselves.
    """
    found: list[str | list[dict[str, str]]] = []
    for part in re.split(r"((?:^\|.*\n?)+)", text, flags=re.MULTILINE):
        if part.startswith("|"):
            found += tables(part)
            continue
        words = re.sub(r"^# .*$", "", part, flags=re.MULTILINE)
        words = re.sub(r"^## ", "#### ", words, flags=re.MULTILINE).strip()
        if words:
            found.append(words)
    return found


def saved_scores(prefix: str, folder: Path = REPORTS) -> list[SavedScore]:
    """Every score report of one agent, with the ones on locked cases first."""
    found = []
    for path in sorted(folder.glob(f"{prefix}-*.md")):
        text = path.read_text()
        cases = re.search(r"^# Scores on the (.+)$", text, flags=re.MULTILINE)
        model = re.search(r"^Model `(.+?)`", text, flags=re.MULTILINE)
        assert cases is not None and model is not None, path
        final = "locked" in cases[1]
        start = "Final score: " if final else ""
        found.append(SavedScore(f"{start}{cases[1]}, {model[1]}", final, text))
    return sorted(found, key=lambda score: not score.final)


def real_attacks(name: str, folder: Path = REPORTS) -> str | None:
    """What a real model did in an attack test, if it was run with one."""
    path = folder / f"{name}-claude-code.md"
    if not path.exists():
        return None
    found = re.search(
        r"^## (?:With a real model|The same 20).*?(?=^## How to read this)",
        path.read_text(),
        flags=re.MULTILINE | re.DOTALL,
    )
    assert found is not None, path
    return found[0]


def tables(text: str) -> list[list[dict[str, str]]]:
    """Every table in a Markdown report, as rows of named cells."""
    found: list[list[dict[str, str]]] = []
    names: list[str] = []
    for line in text.splitlines():
        if not line.startswith("|"):
            names = []
            continue
        cells = [cell.strip(" *") for cell in line.strip("|").split("|")]
        if not names:
            names = cells
            found.append([])
        elif not set("".join(cells)) <= set("-: "):
            found[-1].append(dict(zip(names, cells, strict=True)))
    return found


def numbers(cell: str) -> tuple[int, int]:
    """The two numbers in a cell such as “25 of 100”."""
    match = re.match(r"(\d+) of (\d+)", cell)
    if match is None:
        raise ValueError(f"expected “n of m”, not {cell!r}")
    return int(match[1]), int(match[2])


def worst_case_rows() -> list[WorstCaseRow]:
    short = ["No guard", "Guard only", "Shortstop as built"]
    rows = tables(report("attacks.md"))[0]
    return [
        WorstCaseRow(name, *numbers(row["Attacks that worked"]), row["Fake money lost"])
        for name, row in zip(short, rows, strict=True)
    ]
