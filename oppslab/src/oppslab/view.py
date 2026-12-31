"""Writes out a case file for the model to read.

Amounts are in rupees and dates are in Indian time, written exactly as a reply should
write them. The model copies figures from here, and the draft check looks them up again
in the records.
"""

import json
from datetime import date, datetime

from sqlalchemy import inspect

from oppslab.casefile import CaseFile
from oppslab.draft import MONTHS
from oppslab.models import Record
from oppslab.prepare import Prepared
from oppslab.rulebook import IST


def show_case(file: CaseFile, prepared: Prepared) -> str:
    """The dispute and every record on file about it, as JSON."""
    dispute = file.dispute
    kinds: dict[str, list[dict[str, object]]] = {}
    for record in file.records.values():
        kinds.setdefault(record.__tablename__, []).append(show(record))
    view = {
        "dispute": {
            "payment_id": dispute.payment_id,
            "amount": rupees(dispute.amount_paise),
            "claim": prepared.rule.reason,
            "network": prepared.rule.network,
            "code": prepared.rule.code,
            "code_means": prepared.rule.title,
            "raised_at": moment(dispute.created_at),
            "proof_asked_for": prepared.rule.proof,
            "proof_not_found": prepared.missing,
        },
        "records": kinds,
    }
    return json.dumps(view, ensure_ascii=False)


def show(record: Record) -> dict[str, object]:
    # The ID first, because that is what an answer has to cite.
    shown: dict[str, object] = {"id": record.id}
    for column in inspect(type(record)).column_attrs:
        value = getattr(record, column.key)
        if value is None:
            continue
        if column.key.endswith("_paise"):
            shown[column.key.removesuffix("_paise")] = rupees(value)
        elif isinstance(value, datetime):
            shown[column.key] = moment(value)
        elif isinstance(value, date):
            shown[column.key] = day(value)
        else:
            shown[column.key] = value
    return shown


def rupees(paise: int) -> str:
    return f"₹{paise // 100:,}.{paise % 100:02d}"


def day(value: date) -> str:
    return f"{value.day} {MONTHS[value.month - 1]} {value.year}"


def moment(value: datetime) -> str:
    local = value.astimezone(IST)
    return f"{day(local.date())}, {local:%H:%M}"
