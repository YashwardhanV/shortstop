"""Finds the proof that a rule asks for. Missing proof is listed, and never filled in.

A missing kind doesn't always matter. Two real orders answer a double charge without
any refund.
"""

from collections.abc import Callable, Sequence

from oppslab.casefile import CaseFile
from oppslab.records import BankLine, Payment, Record, Refund, Scan
from oppslab.rulebook import Proof, Reason, Rule

# Razorpay's guide asks for at least two earlier payments by the same customer.
PAST_PAYMENTS_NEEDED = 2


def missing_proof(file: CaseFile, rule: Rule) -> list[Proof]:
    return [p for p in rule.proof if not find_proof(file, rule.reason, p)]


def find_proof(file: CaseFile, reason: Reason, proof: Proof) -> Sequence[Record]:
    return FINDERS[proof](file, reason)


def handover(file: CaseFile) -> Scan | None:
    """The parcel's last scan, if it was handed over with proof at the right address."""
    scans = file.journey("TO_CUSTOMER")
    if not scans:
        return None
    last = scans[-1]
    good = last.status == "DELIVERED" and last.pincode == file.order.pincode
    return last if good and last.handover_proof is not None else None


def charges(file: CaseFile, reason: Reason) -> list[Payment]:
    """The payments in question: both of them when the customer was charged twice."""
    return file.charges if reason == Reason.CHARGED_TWICE else [file.payment]


def processed(file: CaseFile, reason: Reason) -> list[Refund]:
    """Refunds that went out for the payments in question."""
    ids = {charge.id for charge in charges(file, reason)}
    return [r for r in file.refunds if r.payment_id in ids and r.status == "processed"]


def matching_lines(file: CaseFile, reason: Reason) -> list[BankLine]:
    """Bank lines with the same reference and amount as a processed refund."""
    sent = {(r.bank_reference, r.amount_paise) for r in processed(file, reason)}
    return [x for x in file.bank_lines if (x.bank_reference, x.amount_paise) in sent]


def delivery_proof(file: CaseFile, reason: Reason) -> Sequence[Record]:
    scan = handover(file)
    return [scan] if scan else []


def customer_chat(file: CaseFile, reason: Reason) -> Sequence[Record]:
    return [m for m in file.chat if m.sender == "CUSTOMER"]


def shop_policy(file: CaseFile, reason: Reason) -> Sequence[Record]:
    return [p for p in file.policies if p.happened_at <= file.order.happened_at]


def authorisation_log(file: CaseFile, reason: Reason) -> Sequence[Record]:
    """One log for the payment, or one for each charge if two are in question."""
    logs = [file.authorisation(charge) for charge in charges(file, reason)]
    found = [log for log in logs if log is not None and log.result == "APPROVED"]
    return found if len(found) == len(logs) else []


def invoice(file: CaseFile, reason: Reason) -> Sequence[Record]:
    wanted = {charge.id for charge in charges(file, reason)}
    found = [i for i in file.invoices if i.payment_id in wanted]
    return found if {i.payment_id for i in found} == wanted else []


def past_payments(file: CaseFile, reason: Reason) -> Sequence[Record]:
    earlier = file.earlier_payments
    return earlier if len(earlier) >= PAST_PAYMENTS_NEEDED else []


FINDERS: dict[Proof, Callable[[CaseFile, Reason], Sequence[Record]]] = {
    Proof.DELIVERY_PROOF: delivery_proof,
    Proof.CUSTOMER_CHAT: customer_chat,
    Proof.STORE_POLICY: shop_policy,
    Proof.REFUND_RECORD: processed,
    Proof.BANK_STATEMENT: matching_lines,
    Proof.AUTHORISATION_LOG: authorisation_log,
    Proof.INVOICE: invoice,
    Proof.PAST_PAYMENTS: past_payments,
}
