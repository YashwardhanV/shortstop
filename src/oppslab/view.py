"""Writes out a case file for the model to read.

Amounts are in rupees and dates are in Indian time, written the way a reply should write
them. So the model never has to turn paise into rupees, and `facts.py` can look up
whatever it copied.
"""

import json
from datetime import datetime

from oppslab.casefile import CaseFile
from oppslab.records import DAY_ONLY, Record, Saved
from oppslab.rulebook import IST, Proof, Rule
from shortstop.money import in_rupees


def show_case(file: CaseFile, rule: Rule, missing: list[Proof]) -> str:
    """The dispute and every record on file about it, as JSON."""
    dispute = file.dispute
    kinds: dict[str, list[dict[str, object]]] = {}
    for record in file.records.values():
        kinds.setdefault(record.kind, []).append(show(record))
    view = {
        "dispute": {
            "id": dispute.id,
            "payment_id": dispute.payment_id,
            "amount": in_rupees(dispute.amount_paise),
            "claim": rule.reason,
            "network": rule.network,
            "code": rule.code,
            "code_means": rule.title,
            "raised_at": moment(dispute.created_at),
            "proof_asked_for": rule.proof,
            "proof_not_found": missing,
        },
        "records": kinds,
    }
    return json.dumps(view, ensure_ascii=False)


def show(record: Record) -> dict[str, object]:
    # The ID first, because that is what an answer has to cite.
    shown: dict[str, object] = {"id": record.id, "date": when(record)}
    for name, value in record.details.items():
        if name.endswith("_paise"):
            shown[name.removesuffix("_paise")] = in_rupees(value)
        else:
            shown[name] = value
    return shown


def when(record: Saved) -> str:
    """In India. Without a time if only the day is known."""
    write = day if record.kind in DAY_ONLY else moment
    return write(record.happened_at)


def day(value: datetime) -> str:
    local = value.astimezone(IST)
    return f"{local.day} {local:%B %Y}"


def moment(value: datetime) -> str:
    return f"{day(value)}, {value.astimezone(IST):%H:%M}"
