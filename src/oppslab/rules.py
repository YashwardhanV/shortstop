"""Plain rules for what the records settle on their own. No AI.

They never read what somebody wrote. Anything that turns on words is left for the agent.
The agent has to beat `recommend`, and `speaks_against` checks the agent's advice.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from oppslab.casefile import CaseFile
from oppslab.proof import (
    PAST_PAYMENTS_NEEDED,
    authorisation_log,
    handover,
    invoice,
    matching_lines,
    processed,
)
from oppslab.records import Authorisation, Record
from oppslab.rulebook import Choice, Reason

LAST_SCAN = {
    "PICKED_UP": "the parcel was only picked up",
    "IN_TRANSIT": "the parcel is still in transit",
    "OUT_FOR_DELIVERY": "the last scan is on the delivery van",
    "LOST": "the parcel was lost",
    "RETURNED_TO_SENDER": "the parcel was returned",
}


# --- What speaks against fighting ---------------------------------------------------


def speaks_against(file: CaseFile, reason: Reason) -> str | None:
    """Why the records don't prove the shop's side by themselves. None if they do."""
    match reason:
        case Reason.GOODS_NOT_RECEIVED:
            return against_a_delivery(file)
        case Reason.REFUND_NOT_PROCESSED:
            return against_a_refund(file, reason)
        case Reason.CHARGED_TWICE:
            return against_two_purchases(file)
        case Reason.NOT_RECOGNISED:
            return against_the_customer_paying(file)


def against_a_delivery(file: CaseFile) -> str | None:
    scans = file.journey("TO_CUSTOMER")
    if not scans:
        return "the parcel was never sent"
    last = scans[-1]
    if last.status != "DELIVERED":
        return LAST_SCAN[last.status]
    if last.pincode != file.order.pincode:
        return "the parcel was left in another pincode"
    return None if handover(file) else "nobody signed or gave a code for the parcel"


def against_a_refund(file: CaseFile, reason: Reason) -> str | None:
    owed = file.dispute.amount_paise
    if sum(line.amount_paise for line in matching_lines(file, reason)) >= owed:
        return None
    if sum(refund.amount_paise for refund in processed(file, reason)) >= owed:
        return "the refund isn't on the bank statement"
    return "there is no refund of the full amount"


def against_two_purchases(file: CaseFile) -> str | None:
    reason = Reason.CHARGED_TWICE
    if against_a_refund(file, reason) is None:
        return None
    if len(file.charges) != 2:
        return "there aren't exactly two charges to compare"
    first, second = file.charges
    if first.order_id == second.order_id:
        return "both payments are for the same order"
    scans = file.journey("TO_CUSTOMER")
    if not scans or scans[-1].status != "DELIVERED":
        return "the disputed order was never delivered"
    if not invoice(file, reason):
        return "one of the charges has no invoice"
    return None if authorisation_log(file, reason) else "a charge has no approved login"


def against_the_customer_paying(file: CaseFile) -> str | None:
    logs = logins(file)
    if len(logs) != 1:
        return f"the payment has {len(logs)} login records"
    if not approved(logs[0]):
        return "the payment was made without an approved PIN or code"
    if not usual_phone(file, logs[0]):
        return "it was paid from a phone the customer hadn't used before"
    if not usual_home(file):
        return "the parcel went to an address the customer hadn't used before"
    return None if handover(file) else "nobody signed or gave a code for the parcel"


def logins(file: CaseFile) -> list[Authorisation]:
    return [a for a in file.authorisations if a.payment_id == file.payment.id]


def earlier_logins(file: CaseFile) -> list[Authorisation]:
    found = [file.authorisation(payment) for payment in file.earlier_payments]
    return [log for log in found if log is not None]


def approved(log: Authorisation) -> bool:
    return log.result == "APPROVED" and log.factor != "NONE"


def usual_phone(file: CaseFile, log: Authorisation) -> bool:
    phones = Counter(past.device_id for past in earlier_logins(file))
    return phones[log.device_id] >= PAST_PAYMENTS_NEEDED


def usual_home(file: CaseFile) -> bool:
    homes = {file.order_of(payment).pincode for payment in file.earlier_payments}
    return file.order.pincode in homes


# --- Checking the model's advice ----------------------------------------------------


def why_not(
    file: CaseFile, reason: Reason, choice: Choice, explained_by: str | None
) -> str | None:
    """Why advice that goes against the records can't stand. None if it can.

    The records may be wrong, and somebody's words may show it. But what people write
    only counts against their own side: anybody can type what helps them.
    """
    against = speaks_against(file, reason)
    side = file.side_of(explained_by) if explained_by else None
    if choice == Choice.FIGHT and against and side != "customer":
        return f"{against}, and nothing that the customer wrote explains it"
    if choice == Choice.ACCEPT and not against and side != "shop":
        return (
            "the records prove the shop's side, and nothing that the shop or the "
            "courier wrote says otherwise"
        )
    return None


# --- What the rules would do --------------------------------------------------------


@dataclass(frozen=True)
class Answer:
    choice: Choice
    evidence_ids: list[str]


def fight(*records: Record) -> Answer:
    return Answer(Choice.FIGHT, ids(records))


def accept(*records: Record) -> Answer:
    return Answer(Choice.ACCEPT, ids(records))


def more_proof(*records: Record) -> Answer:
    return Answer(Choice.MORE_PROOF, ids(records))


def ids(records: Sequence[Record]) -> list[str]:
    return [record.id for record in records]


def recommend(file: CaseFile, reason: Reason) -> Answer | None:
    """What to do about the dispute, or None when the rules can't be sure."""
    match reason:
        case Reason.GOODS_NOT_RECEIVED:
            return about_delivery(file)
        case Reason.REFUND_NOT_PROCESSED:
            return about_a_refund(file)
        case Reason.CHARGED_TWICE:
            return about_two_charges(file)
        case Reason.NOT_RECOGNISED:
            return about_a_stranger(file)


def about_delivery(file: CaseFile) -> Answer | None:
    """The courier's last scan decides, unless it is a delivery without proof."""
    scans = file.journey("TO_CUSTOMER")
    if not scans:
        return None
    last = scans[-1]
    if last.status in ("LOST", "RETURNED_TO_SENDER"):
        return accept(last, file.order)
    if last.status == "DELIVERED":
        if last.pincode != file.order.pincode:
            return accept(last, file.order)
        return fight(last, file.order) if handover(file) else None
    wrote_since = any(
        m.sender == "CUSTOMER" and m.happened_at > last.happened_at for m in file.chat
    )
    return None if wrote_since else more_proof(last, file.order)


def refund_answer(file: CaseFile, reason: Reason) -> Answer | None:
    """The answer when refunds cover the disputed amount, or None if they don't."""
    refunds = processed(file, reason)
    lines = matching_lines(file, reason)
    owed = file.dispute.amount_paise
    if sum(line.amount_paise for line in lines) >= owed:
        return fight(*refunds, *lines)
    if sum(refund.amount_paise for refund in refunds) >= owed:
        return more_proof(*refunds)
    return None


def about_a_refund(file: CaseFile) -> Answer | None:
    """Once the item is back with the shop, the full amount is owed."""
    answer = refund_answer(file, Reason.REFUND_NOT_PROCESSED)
    if answer:
        return answer
    back = file.journey("RETURN")
    if back and back[-1].status == "DELIVERED":
        return accept(back[-1])
    return None


def about_two_charges(file: CaseFile) -> Answer | None:
    """Two delivered orders are two purchases. One order charged twice is a mistake."""
    reason = Reason.CHARGED_TWICE
    answer = refund_answer(file, reason)
    if answer:
        return answer
    if len(file.charges) != 2:
        return None
    first, second = file.charges
    invoices, logs = invoice(file, reason), authorisation_log(file, reason)
    if first.order_id == second.order_id:
        # Each charge has its own invoice, so it may be two pieces after all.
        return None if invoices else accept(first, second)
    scans = file.journey("TO_CUSTOMER")
    if not scans or scans[-1].status != "DELIVERED":
        return None
    if invoices and logs:
        return fight(*invoices, *logs)
    return more_proof(first, second)


def about_a_stranger(file: CaseFile) -> Answer | None:
    """The usual phone and the usual home, or neither of them."""
    logs = logins(file)
    if not logs:
        return more_proof(file.payment)
    if len(logs) > 1:
        return None
    (log,) = logs
    past = earlier_logins(file)
    phone, home = usual_phone(file, log), usual_home(file)
    if not approved(log) and not phone and not home:
        return accept(log, *past, file.order)
    delivery = handover(file)
    if approved(log) and phone and home and delivery:
        return fight(log, *past, delivery)
    return None
