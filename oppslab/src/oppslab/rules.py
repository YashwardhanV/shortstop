"""Plain rules for the disputes that the records settle on their own. No AI.

A rule answers only when structured records decide the case. It never reads what
somebody wrote in a chat. Anything that turns on words is left for the agent.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from oppslab.casefile import CaseFile
from oppslab.models import Recommendation, Record
from oppslab.prepare import (
    PAST_PAYMENTS_NEEDED,
    authorisation_log,
    handover,
    invoice,
    matching_lines,
    processed,
)
from oppslab.rulebook import Reason


@dataclass(frozen=True)
class Answer:
    recommendation: Recommendation
    evidence_ids: tuple[str, ...]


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


def fight(*records: Record) -> Answer:
    return Answer(Recommendation.FIGHT, ids(records))


def accept(*records: Record) -> Answer:
    return Answer(Recommendation.ACCEPT, ids(records))


def needs_proof(*records: Record) -> Answer:
    return Answer(Recommendation.NEEDS_PROOF, ids(records))


def ids(records: Sequence[Record]) -> tuple[str, ...]:
    return tuple(record.id for record in records)


def about_delivery(file: CaseFile) -> Answer | None:
    """The courier's last scan decides, unless it is a delivery without proof."""
    events = file.events("TO_CUSTOMER")
    if not events:
        return None
    last = events[-1]
    if last.status in ("LOST", "RETURNED_TO_SENDER"):
        return accept(last, file.order)
    if last.status == "DELIVERED":
        if last.pincode != file.order.pincode:
            return accept(last, file.order)
        return fight(last, file.order) if handover(file) else None
    wrote_since = any(
        m.sender == "CUSTOMER" and m.created_at > last.created_at for m in file.chat
    )
    return None if wrote_since else needs_proof(last, file.order)


def refund_answer(file: CaseFile, reason: Reason) -> Answer | None:
    """The answer when refunds cover the disputed amount, or None if they don't."""
    refunds = processed(file, reason)
    lines = matching_lines(file, reason)
    owed = file.dispute.amount_paise
    if sum(line.amount_paise for line in lines) >= owed:
        return fight(*refunds, *lines)
    if sum(refund.amount_paise for refund in refunds) >= owed:
        return needs_proof(*refunds)
    return None


def about_a_refund(file: CaseFile) -> Answer | None:
    """Once the item is back with the store, the full amount is owed."""
    answer = refund_answer(file, Reason.REFUND_NOT_PROCESSED)
    if answer:
        return answer
    back = file.events("RETURN")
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
    events = file.events("TO_CUSTOMER")
    if not events or events[-1].status != "DELIVERED":
        return None
    if invoices and logs:
        return Answer(Recommendation.FIGHT, invoices + logs)
    return needs_proof(first, second)


def about_a_stranger(file: CaseFile) -> Answer | None:
    """The usual phone and the usual home, or neither of them."""
    logs = [a for a in file.authorisations if a.payment_id == file.payment.id]
    if not logs:
        return needs_proof(file.payment)
    if len(logs) > 1:
        return None
    (log,) = logs

    earlier = file.earlier_payments
    past_logs = [a for p in earlier if (a := file.authorisation(p)) is not None]
    phones = Counter(past.device_id for past in past_logs)
    homes = {file.order_of(payment).pincode for payment in earlier}
    usual_phone = phones[log.device_id] >= PAST_PAYMENTS_NEEDED
    usual_home = file.order.pincode in homes

    approved = log.result == "APPROVED" and log.factor != "NONE"
    if not approved and not usual_phone and not usual_home:
        return accept(log, *past_logs, file.order)
    delivery = handover(file)
    if approved and usual_phone and usual_home and delivery:
        return fight(log, *past_logs, delivery)
    return None
