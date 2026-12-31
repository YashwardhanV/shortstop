"""What plain code settles before anyone decides what to do about a dispute.

Is there still time, which rule applies, and which of the proof it asks for is on
file. Missing proof is only ever listed. Nothing here fills a gap.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from oppslab.casefile import CaseFile
from oppslab.models import CourierEvent, Payment, Refund, StatementLine
from oppslab.rulebook import IST, NoRuleError, Proof, Reason, Rule, load_rulebook

# Razorpay's guide asks for at least two earlier payments by the same customer.
PAST_PAYMENTS_NEEDED = 2


@dataclass(frozen=True)
class Stopped:
    """Nobody should go on with this dispute until a person has looked at it."""

    why: str


@dataclass(frozen=True)
class Prepared:
    rule: Rule
    rulebook_version: str
    time_left: timedelta
    # For each kind of proof the rule asks for, the records that provide it.
    found: dict[Proof, tuple[str, ...]]

    @property
    def missing(self) -> tuple[Proof, ...]:
        return tuple(proof for proof, records in self.found.items() if not records)


def prepare(file: CaseFile, now: datetime) -> Prepared | Stopped:
    if now.tzinfo is None:
        raise ValueError("now needs a time zone")
    dispute = file.dispute
    if dispute.status != "open":
        return Stopped(f"the dispute is {dispute.status}, not open")
    time_left = dispute.respond_by - now
    if time_left <= timedelta(0):
        return Stopped(f"the deadline passed at {dispute.respond_by:%Y-%m-%d %H:%M %Z}")
    if dispute.network is None or dispute.gateway_code is None:
        return Stopped("the dispute has no network code")
    book = load_rulebook()
    try:
        rule = book.pick(dispute.network, dispute.gateway_code, dispute.created_at)
    except NoRuleError as error:
        return Stopped(str(error))
    found = {proof: FINDERS[proof](file, rule.reason) for proof in rule.proof}
    return Prepared(rule, book.version, time_left, found)


# --- Finding proof ------------------------------------------------------------------


def handover(file: CaseFile) -> CourierEvent | None:
    """The parcel's last scan, if it was handed over with proof at the right address."""
    events = file.events("TO_CUSTOMER")
    if not events:
        return None
    last = events[-1]
    good = last.status == "DELIVERED" and last.pincode == file.order.pincode
    return last if good and last.handover_proof is not None else None


def charges(file: CaseFile, reason: Reason) -> list[Payment]:
    """The payments in question: both of them when the customer was charged twice."""
    return file.charges if reason == Reason.CHARGED_TWICE else [file.payment]


def processed(file: CaseFile, reason: Reason) -> list[Refund]:
    """Refunds that went out for the payments in question."""
    ids = {charge.id for charge in charges(file, reason)}
    return [r for r in file.refunds if r.payment_id in ids and r.status == "processed"]


def matching_lines(file: CaseFile, reason: Reason) -> list[StatementLine]:
    """Bank lines with the same reference and amount as a processed refund."""
    sent = {(r.bank_reference, r.amount_paise) for r in processed(file, reason)}
    return [
        x for x in file.statement_lines if (x.bank_reference, x.amount_paise) in sent
    ]


def delivery_proof(file: CaseFile, reason: Reason) -> tuple[str, ...]:
    event = handover(file)
    return (event.id,) if event else ()


def customer_chat(file: CaseFile, reason: Reason) -> tuple[str, ...]:
    return tuple(m.id for m in file.chat if m.sender == "CUSTOMER")


def store_policy(file: CaseFile, reason: Reason) -> tuple[str, ...]:
    ordered_on = file.order.placed_at.astimezone(IST).date()
    return tuple(p.id for p in file.policies if p.valid_from <= ordered_on)


def refund_record(file: CaseFile, reason: Reason) -> tuple[str, ...]:
    return tuple(refund.id for refund in processed(file, reason))


def bank_statement(file: CaseFile, reason: Reason) -> tuple[str, ...]:
    return tuple(line.id for line in matching_lines(file, reason))


def authorisation_log(file: CaseFile, reason: Reason) -> tuple[str, ...]:
    """One log for the payment, or one for each charge if two are in question."""
    logs = [file.authorisation(charge) for charge in charges(file, reason)]
    found = [log.id for log in logs if log is not None and log.result == "APPROVED"]
    return tuple(found) if len(found) == len(logs) else ()


def invoice(file: CaseFile, reason: Reason) -> tuple[str, ...]:
    wanted = {charge.id for charge in charges(file, reason)}
    found = [i for i in file.invoices if i.payment_id in wanted]
    if {i.payment_id for i in found} != wanted:
        return ()
    return tuple(i.id for i in found)


def past_payments(file: CaseFile, reason: Reason) -> tuple[str, ...]:
    earlier = tuple(payment.id for payment in file.earlier_payments)
    return earlier if len(earlier) >= PAST_PAYMENTS_NEEDED else ()


FINDERS: dict[Proof, Callable[[CaseFile, Reason], tuple[str, ...]]] = {
    Proof.DELIVERY_PROOF: delivery_proof,
    Proof.CUSTOMER_CHAT: customer_chat,
    Proof.STORE_POLICY: store_policy,
    Proof.REFUND_RECORD: refund_record,
    Proof.BANK_STATEMENT: bank_statement,
    Proof.AUTHORISATION_LOG: authorisation_log,
    Proof.INVOICE: invoice,
    Proof.PAST_PAYMENTS: past_payments,
}
