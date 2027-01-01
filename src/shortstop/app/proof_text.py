"""Says what a record proves, in one plain sentence of our own.

The sentence holds amounts, dates and IDs. What a person typed, such as a chat or a
courier's note, is kept apart, so that it can't sound like Shortstop. All times are
in India.
"""

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from oppslab.models import ProofRecord
from oppslab.records import DAY_ONLY, Saved
from oppslab.rulebook import IST
from oppslab.view import day
from shortstop.app.views import ProofView
from shortstop.approvals import evidence, plain
from shortstop.models import LedgerEntry, Payment, SettlementLine
from shortstop.money import in_rupees

UNKNOWN = "A record from the shop's files."

CODES = {"UPI_PIN": "a UPI PIN", "OTP": "a one-time code", "SIGNATURE": "a signature"}

SCANS = {
    "PICKED_UP": "The courier picked up {}",
    "IN_TRANSIT": "The courier had {} on the way",
    "OUT_FOR_DELIVERY": "The courier took out {} for delivery",
    "DELIVERED": "The courier marked {} as delivered",
    "LOST": "The courier marked {} as lost",
    "RETURNED_TO_SENDER": "The courier sent {} back",
}

# The field of each kind that a person typed.
TYPED = {
    "customer": ["name"],
    "order": ["item"],
    "bank": ["description"],
    "delivery": ["note"],
    "chat": ["text"],
    "policy": ["title", "text"],
}


def proof(session: Session, record_id: str) -> ProofView:
    """Read from the database, and not from what the agent said about it."""
    shown = plain(record_id)
    line = session.get(SettlementLine, record_id)
    if line is not None:
        return ProofView(id=shown, says=line_says(line))
    entry = session.get(LedgerEntry, record_id)
    if entry is not None:
        return ProofView(id=shown, says=entry_says(entry))
    payment = session.get(Payment, record_id)
    if payment is not None:
        return ProofView(id=shown, says=paid_says(payment))
    record = session.get(ProofRecord, record_id)
    if record is not None:
        return ProofView(
            id=shown,
            says=record_says(record),
            typed=typed_in(record),
            # A sentence leaves things out, so everything on file comes along.
            record=evidence(session, record_id),
        )
    return ProofView(id=shown, says="NOT FOUND. No record has this ID.")


def line_says(line: SettlementLine) -> str:
    amount = in_rupees(line.credit or line.debit)
    if not line.credit and not line.debit:
        return "This line of the settlement report moved no money."
    if line.settled_at is None or not line.settled:
        return f"{amount} is in the settlement report, but it isn't settled yet."
    date = day(line.settled_at)
    if line.type == "payment" and line.credit:
        if line.fee and line.amount - line.fee == line.credit:
            return (
                f"{amount} arrived on {date}. The payment was "
                f"{in_rupees(line.amount)}, less a fee of {in_rupees(line.fee)}."
            )
        return f"{amount} arrived on {date} for a payment."
    reason = {
        "payment": "for a payment",
        "refund": "for a refund",
        "transfer": "as a transfer",
    }.get(line.type, "as an adjustment")
    if line.type == "adjustment" and line.dispute_id:
        reason = "for a dispute"
    moved = "was added" if line.credit else "was taken out"
    return f"{amount} {moved} on {date} {reason}."


def entry_says(entry: LedgerEntry) -> str:
    # Money that leaves is written with a minus, which the word already says.
    paise = entry.amount_paise if entry.entry_type == "PAYMENT" else -entry.amount_paise
    if entry.entry_type == "TRANSFER":
        paise = abs(paise)
    date = f"{entry.entry_date.day} {entry.entry_date:%B %Y}"
    return (
        f"The books have a {plain(entry.entry_type).lower()} of {in_rupees(paise)} "
        f"on {date}, under the ID {plain(entry.reference)}."
    )


def paid_says(payment: Payment) -> str:
    amount, when = in_rupees(payment.amount_paise), on(payment.created_at)
    order = f"for {plain(payment.order_id)}"
    if payment.status == "captured":
        return f"The customer paid {amount} {when}, {order}."
    return (
        f"A payment of {amount} {when}, {order}, has the status "
        f"“{plain(payment.status)}”."
    )


def record_says(record: Saved) -> str:
    """What the shop has on file for a dispute. Something new is never guessed at."""
    fields = record.details
    when = on(record.happened_at, day_only=record.kind in DAY_ONLY)
    amount = in_rupees(int(fields.get("amount_paise", 0)))
    match record.kind:
        case "delivery":
            return scan_says(fields, when)
        case "chat" if fields.get("sender") in ("CUSTOMER", "SHOP"):
            return f"The {fields['sender'].lower()} wrote this {when}."
        case "refund" if fields.get("status") == "processed":
            return f"The shop refunded {amount} {when}."
        case "refund" if fields.get("status") == "failed":
            return f"A refund of {amount} failed {when}."
        case "bank":
            return f"{amount} left the shop's bank account {when}."
        case "authorisation" if fields.get("result") == "APPROVED":
            code = CODES.get(str(fields.get("factor")))
            how = f"with {code}" if code else "without a code"
            return f"The payment was approved {how} {when}."
        case "authorisation" if fields.get("result") == "DECLINED":
            return f"The payment was declined {when}."
        case "payment" if fields.get("status") == "captured":
            return f"The customer paid {amount} {when}."
        case "order":
            return f"The customer ordered this for {amount} {when}."
        case "invoice":
            return f"The shop wrote an invoice of {amount} {when}."
        case "policy":
            return f"The shop has had this policy since {when.removeprefix('on ')}."
        case "customer":
            return f"The shop has known this customer since {when.removeprefix('on ')}."
    return UNKNOWN


def scan_says(fields: dict[str, Any], when: str) -> str:
    scan = SCANS.get(str(fields.get("status")))
    if scan is None:
        return UNKNOWN
    returned = fields.get("direction") == "RETURN"
    parcel = "the returned parcel" if returned else "the parcel"
    says = f"{scan.format(parcel)} {when}"
    if fields.get("status") == "DELIVERED":
        code = CODES.get(str(fields.get("handover_proof")))
        says += f", with {code}" if code else ", without a code or a signature"
    return f"{says}."


def typed_in(record: Saved) -> str | None:
    fields = [record.details.get(name) for name in TYPED.get(record.kind, [])]
    return plain(": ".join(str(field) for field in fields if field)) or None


def on(value: datetime, day_only: bool = False) -> str:
    """“on 12 October 2026 at 04:00”. A file with only a date is saved as midnight."""
    local = value.astimezone(IST)
    if day_only or (local.hour, local.minute, local.second) == (0, 0, 0):
        return f"on {day(value)}"
    return f"on {day(value)} at {local:%H:%M}"
