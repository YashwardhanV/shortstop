"""Checks what the model wrote against the records. No AI.

It can show that a number, a date or an ID is not in the records. It can't show that a
sentence is true, so a person still has to read every reply.
"""

import json
import re
from calendar import month_name
from collections.abc import Sequence
from decimal import Decimal

from oppslab.casefile import DisputeFacts
from oppslab.records import DAY_ONLY, Saved
from oppslab.rulebook import IST

ID = re.compile(r"\b[a-z]+_\w+")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# What somebody typed is proof that they said it, and not that it is true.
TYPED = {("chat", "text"), ("delivery", "note")}
MONTHS = {name.lower(): number for number, name in enumerate(month_name) if name}


def unsupported(
    sentence: str, cited: Sequence[Saved], dispute: DisputeFacts
) -> list[str]:
    """The IDs, numbers and months in a sentence that its records don't have."""
    ids = {dispute.id, dispute.payment_id}
    numbers, months = {Decimal(dispute.amount_paise) / 100}, set[int]()
    for record in cited:
        ids.add(record.id)
        at = record.happened_at.astimezone(IST)
        months.add(at.month)
        when = [at.day, at.month, at.year]
        if record.kind not in DAY_ONLY:
            when += [at.hour, at.hour % 12 or 12, at.minute]
        numbers |= {Decimal(n) for n in when}
        for name, value in record.details.items():
            if (record.kind, name) in TYPED:
                continue
            if name.endswith("_paise"):
                # Only in rupees. In paise it would look a hundred times too large.
                numbers.add(Decimal(value) / 100)
                continue
            text = value if isinstance(value, str) else json.dumps(value)
            ids |= set(ID.findall(text))
            numbers |= numbers_in(ID.sub(" ", text))

    rest = ID.sub(" ", sentence)
    words = re.findall(r"[A-Za-z]+", rest)
    return [
        *(found for found in ID.findall(sentence) if found not in ids),
        *(
            found
            for found in NUMBER.findall(rest)
            if Decimal(found.replace(",", "")) not in numbers
        ),
        # “May” is also an ordinary word, so only count it when it starts a date.
        *(
            word
            for word in words
            if word[0].isupper()
            and MONTHS.get(word.lower(), 0) not in {0, *months}
            and (word != "May" or re.search(r"\d+\s+May\b|\bMay\s+\d", rest))
        ),
    ]


def unproved_facts(
    reply: str, opening: str, records: Sequence[Saved], dispute: DisputeFacts
) -> list[str]:
    """Check a finished reply from its text alone, as the bank would get it.

    Every part must end with the records that prove it, like “It arrived. [rec_1]”.
    """
    on_file = {record.id: record for record in records}
    problems = []
    *parts, rest = re.split(r"\s*\[([^\]]*)\]\s*", reply.removeprefix(opening).strip())
    if rest:
        problems.append(f"no evidence: {rest}")
    for words, ids in zip(parts[::2], parts[1::2], strict=True):
        cited = [on_file.get(evidence_id.strip()) for evidence_id in ids.split(",")]
        known = [record for record in cited if record is not None]
        wrong = unsupported(words, known, dispute)
        if len(known) < len(cited) or wrong:
            problems.append(f"{', '.join(wrong) or ids} in: {words}")
    return problems


def numbers_in(text: str) -> set[Decimal]:
    return {Decimal(found.replace(",", "")) for found in NUMBER.findall(text)}
