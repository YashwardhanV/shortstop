"""Checks a draft reply before anyone can send it.

Every sentence must cite a record from this case, and every amount, date, number and ID
in it must appear in a record that the same sentence cites. So a real ID can't be used
to back an invented figure.

What this can't see is meaning. "The customer was rude" passes if it cites any real
record, which is one reason a person approves the exact text before it is sent.
"""

import re
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import inspect

from oppslab.casefile import CaseFile
from oppslab.models import Record
from oppslab.rulebook import IST

# Razorpay's limit for the `summary` of a contested dispute.
MAX_LENGTH = 1000

RECORD_ID = re.compile(r"\b[a-z]+_[A-Za-z0-9]{10,}\b")
AMOUNT = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)
MONTHS = (
    "January February March April May June July August September October November "
    "December"
).split()
DAY = re.compile(rf"\b(\d{{1,2}}) ({'|'.join(MONTHS)}) (\d{{4}})\b")
NUMBER = re.compile(r"\d+")
NEW_SENTENCE = re.compile(r"[.!?]\s+\S|\n")


class Sentence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    evidence_ids: tuple[str, ...]


class Draft(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sentences: tuple[Sentence, ...]

    @property
    def text(self) -> str:
        return " ".join(sentence.text for sentence in self.sentences)


def find_problems(draft: Draft, file: CaseFile) -> list[str]:
    """Why this draft must not be used. An empty list means it passed."""
    if not draft.sentences:
        return ["the draft is empty"]
    problems = [
        f"sentence {number}: {problem}"
        for number, sentence in enumerate(draft.sentences, start=1)
        for problem in check_sentence(sentence, file)
    ]
    if len(draft.text) > MAX_LENGTH:
        problems.append(
            f"the draft has {len(draft.text)} characters, and Razorpay takes "
            f"{MAX_LENGTH}"
        )
    return problems


def check_sentence(sentence: Sentence, file: CaseFile) -> list[str]:
    if not sentence.text.strip():
        return ["it has no text"]
    problems = []
    if not sentence.evidence_ids:
        problems.append("it has no evidence")
    cited = []
    for record_id in sentence.evidence_ids:
        if record_id in file.records:
            cited.append(file.records[record_id])
        else:
            problems.append(f"{record_id} is not in this case")
    # Checked without amounts, because "Rs. 500" has a full stop inside it.
    if NEW_SENTENCE.search(AMOUNT.sub("", sentence.text).strip()):
        problems.append("it holds more than one sentence")
    problems.extend(
        f"{claim} is not in the evidence it cites"
        for claim in unproved_figures(sentence.text, cited)
    )
    return problems


def unproved_figures(text: str, cited: Iterable[Record]) -> list[str]:
    """The figures in the text that no cited record contains."""
    known = Figures(cited)
    unproved = []

    def check(pattern: re.Pattern[str], text: str) -> str:
        """Test what matches, then take it out so it isn't read twice."""
        for match in pattern.finditer(text):
            if not known.has(pattern, match):
                unproved.append(match.group())
        return pattern.sub(" ", text)

    for pattern in (RECORD_ID, AMOUNT, DAY, NUMBER):
        text = check(pattern, text)
    return unproved


class Figures:
    """Every ID, amount, date and number that a few records contain."""

    def __init__(self, records: Iterable[Record]) -> None:
        self.words: set[str] = set()
        self.paise: set[int] = set()
        self.days: set[date] = set()
        for record in records:
            for column in inspect(type(record)).column_attrs:
                self._add(getattr(record, column.key))
        # Without IDs, whose random digits would let an invented number pass.
        self.numbers = {
            number
            for word in self.words
            for number in NUMBER.findall(RECORD_ID.sub(" ", word))
        }

    def _add(self, value: object) -> None:
        match value:
            case str():
                self.words.add(value)
            case int():
                self.paise.add(value)
            case datetime():
                self.days.add(value.astimezone(IST).date())
            case date():
                self.days.add(value)

    def has(self, pattern: re.Pattern[str], match: re.Match[str]) -> bool:
        if pattern is RECORD_ID:
            return match.group() in self.words
        if pattern is AMOUNT:
            return Decimal(match.group(1).replace(",", "")) * 100 in self.paise
        if pattern is DAY:
            day, month, year = match.groups()
            try:
                named = date(int(year), MONTHS.index(month) + 1, int(day))
            except ValueError:
                return False
            return named in self.days
        return match.group() in self.numbers
