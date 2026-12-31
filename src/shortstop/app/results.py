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


def score_reports() -> list[Path]:
    return sorted(REPORTS.glob("scores-*.md"))


def dispute_score_reports() -> list[Path]:
    return sorted(REPORTS.glob("disputes-*.md"))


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
