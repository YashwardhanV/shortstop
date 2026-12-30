"""Checks an answer against the records the agent looked at. No AI.

The agent names causes and cites records. It never states an amount: the code here
reads each amount from the cited records. If it stated them itself, it could copy the
difference from the case and call it explained.
"""

from collections.abc import Iterable, Sequence

from shortstop.causes import Cause, Part
from shortstop.money import paise_to_rupees
from shortstop.tools import (
    CaseRow,
    LedgerEntryRow,
    PaymentRow,
    Row,
    SettlementLineRow,
    SimilarReferenceRow,
)

ID_FIELDS = (
    "id",
    "entity_id",
    "payment_id",
    "order_id",
    "dispute_id",
    "settlement_id",
    "reference",
    "transaction_id",
    "ledger_transaction_id",
)


class NotProvedError(Exception):
    """The records don't support the answer. The message says why."""


class Records:
    """Every row the tools returned during one run."""

    def __init__(self) -> None:
        self.rows: dict[tuple[type[Row], str], Row] = {}
        self.ids: set[str] = set()

    def add(self, rows: Iterable[Row]) -> None:
        for row in rows:
            ids = [getattr(row, name, None) for name in ID_FIELDS]
            if isinstance(row, SimilarReferenceRow):
                ids += row.entry_ids
            self.ids.update(value for value in ids if value is not None)
            key = row.reference if isinstance(row, SimilarReferenceRow) else row.id  # type: ignore[attr-defined]
            self.rows[type(row), key] = row

    def of[R: Row](self, kind: type[R]) -> list[R]:
        return [row for row in self.rows.values() if isinstance(row, kind)]


def prove(
    case: CaseRow, findings: Sequence[tuple[Cause, list[str]]], records: Records
) -> list[Part]:
    """Work out what each finding explains, and require it to be the full difference."""
    for _, cited in findings:
        for evidence_id in cited:
            if evidence_id not in records.ids:
                raise NotProvedError(f"{evidence_id} did not come from a tool")
    if not findings:
        return []

    # A mistyped reference is settled first, because it says where in the books to
    # look for the fee.
    checker = Checker(case, records)
    in_order = sorted(findings, key=lambda f: f[0] != Cause.WRONG_REFERENCE)
    proved = {id(finding): checker.check(*finding) for finding in in_order}
    parts = [proved[id(finding)] for finding in findings]

    used = [(part.cause, ref) for part in parts for ref in part.evidence_ids]
    if len(used) != len(set(used)) or len(proved) != len(findings):
        raise NotProvedError("the same record was used twice")
    explained = sum(part.amount_paise for part in parts)
    if explained != case.difference_paise:
        raise NotProvedError(
            f"the records explain ₹{paise_to_rupees(explained)} "
            f"of the ₹{paise_to_rupees(case.difference_paise)} difference"
        )
    return parts


class Checker:
    def __init__(self, case: CaseRow, records: Records) -> None:
        self.case = case
        self.payment_id = case.transaction_id or case.ledger_transaction_id
        self.lines = [
            line
            for line in records.of(SettlementLineRow)
            if self.payment_id in (line.entity_id, line.payment_id)
        ]
        self.payments = {row.id: row for row in records.of(PaymentRow)}
        self.entries = records.of(LedgerEntryRow)
        self.similar = [
            row
            for row in records.of(SimilarReferenceRow)
            if not row.belongs_to_a_payment
        ]
        # The names this payment goes by in the books.
        self.references = {self.payment_id}

    def check(self, cause: Cause, cited: list[str]) -> Part:
        match cause:
            case Cause.FEE_DEDUCTED:
                return self.fee(set(cited))
            case Cause.REFUND_NETTED:
                return self.refund(set(cited))
            case Cause.DISPUTE_DEDUCTED:
                return self.dispute(set(cited))
            case Cause.SETTLED_LATER:
                return self.settled_later(set(cited))
            case Cause.PAID_TWICE:
                return self.paid_twice(set(cited))
            case Cause.WRONG_REFERENCE:
                return self.wrong_reference(set(cited))
            case Cause.LEDGER_ERROR:
                return self.ledger_error(set(cited))
            case Cause.UNKNOWN:
                raise NotProvedError("UNKNOWN has no evidence")

    def fee(self, cited: set[str]) -> Part:
        line = self.payment_line(cited)
        self.not_in_the_books("FEE")
        return Part(Cause.FEE_DEDUCTED, line.fee, [line.id])

    def refund(self, cited: set[str]) -> Part:
        refunds = [
            line
            for line in self.cited_lines("refund", cited)
            if line.settlement_id == self.case.settlement_id
        ]
        if not refunds:
            raise NotProvedError("no refund from this settlement was cited")
        self.not_in_the_books("REFUND")
        return Part(
            Cause.REFUND_NETTED,
            sum(line.debit for line in refunds),
            [line.id for line in refunds],
        )

    def dispute(self, cited: set[str]) -> Part:
        disputes = [
            line
            for line in self.cited_lines("adjustment", cited)
            if line.settlement_id == self.case.settlement_id
            and line.dispute_id is not None
        ]
        if not disputes:
            raise NotProvedError("no dispute from this settlement was cited")
        return Part(
            Cause.DISPUTE_DEDUCTED,
            sum(line.debit - line.credit for line in disputes),
            [line.id for line in disputes],
        )

    def settled_later(self, cited: set[str]) -> Part:
        if self.case.gateway_amount_paise is not None:
            raise NotProvedError("the payment did arrive in this settlement")
        line = self.payment_line(cited)
        if (
            line.settled_at is None
            or self.case.settled_at is None
            or line.settled_at <= self.case.settled_at
        ):
            raise NotProvedError("the payment was not settled later")
        return Part(Cause.SETTLED_LATER, line.credit, [line.id])

    def paid_twice(self, cited: set[str]) -> Part:
        if self.case.ledger_amount_paise is not None:
            raise NotProvedError("the books already have this payment")
        line = self.payment_line(cited | {self.payment_id or ""})
        payment = self.payments.get(self.payment_id or "")
        others = [
            other
            for other in self.payments.values()
            if payment is not None
            and other.id != payment.id
            and (other.order_id, other.amount_paise, other.status)
            == (payment.order_id, payment.amount_paise, payment.status)
        ]
        if payment is None or not others:
            raise NotProvedError("no second payment for the same order was found")
        return Part(Cause.PAID_TWICE, -line.credit, [others[0].id, payment.id, line.id])

    def wrong_reference(self, cited: set[str]) -> Part:
        if self.case.ledger_amount_paise is not None:
            raise NotProvedError("the books already have this payment")
        if len(self.similar) > 1:
            raise NotProvedError("more than one reference could be the typo")
        for row in self.similar:
            if cited & {row.reference, *row.entry_ids}:
                self.references.add(row.reference)
                return Part(Cause.WRONG_REFERENCE, -row.total_paise, row.entry_ids)
        raise NotProvedError("no similar reference was cited")

    def ledger_error(self, cited: set[str]) -> Part:
        payment = self.payments.get(self.payment_id or "")
        sales = [
            entry
            for entry in self.booked()
            if entry.entry_type == "PAYMENT" and cited & {entry.id, entry.reference}
        ]
        if payment is None or len(sales) != 1:
            raise NotProvedError("a payment and one ledger entry for it are needed")
        (sale,) = sales
        wrong = sale.amount_paise - payment.amount_paise
        if wrong == 0 and sale.account_number == payment.account_number:
            raise NotProvedError("there is nothing wrong with that ledger entry")
        return Part(Cause.LEDGER_ERROR, wrong, [sale.id, payment.id])

    def cited_lines(self, type: str, cited: set[str]) -> list[SettlementLineRow]:
        return [
            line
            for line in self.lines
            if line.type == type
            and cited & {line.id, line.entity_id, line.dispute_id or line.id}
        ]

    def payment_line(self, cited: set[str]) -> SettlementLineRow:
        lines = self.cited_lines("payment", cited)
        if len(lines) != 1:
            raise NotProvedError("the payment's own settlement line was not cited")
        return lines[0]

    def booked(self) -> list[LedgerEntryRow]:
        return [entry for entry in self.entries if entry.reference in self.references]

    def not_in_the_books(self, entry_type: str) -> None:
        booked = self.booked()
        if not booked:
            raise NotProvedError("the books were not checked for this payment")
        if any(entry.entry_type == entry_type for entry in booked):
            raise NotProvedError(f"the {entry_type.lower()} is already in the books")
