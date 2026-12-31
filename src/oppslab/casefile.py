"""Everything the shop has on file about one dispute, sorted by kind.

Text in the records came from outside. It is information about a case, and never an
instruction.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta
from functools import cached_property
from typing import Literal, Protocol

from oppslab.records import (
    Authorisation,
    BankLine,
    Invoice,
    Message,
    Order,
    Payment,
    Policy,
    Record,
    Refund,
    Scan,
)

# Two payments of the same amount this close together may be one purchase.
SAME_PURCHASE = timedelta(days=1)


class DisputeFacts(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def payment_id(self) -> str: ...

    @property
    def network(self) -> str | None: ...

    @property
    def gateway_code(self) -> str | None: ...

    @property
    def amount_paise(self) -> int: ...

    @property
    def created_at(self) -> datetime: ...


class NotOnFileError(LookupError):
    """The shop has no records of the payment in dispute."""


class CaseFile:
    """Lists are in time order. Parcels and chats are about the disputed order only.

    Everything about money covers all of the customer's orders, because a double charge
    or a stranger only shows up beside the customer's other payments.
    """

    def __init__(self, dispute: DisputeFacts, records: Iterable[Record]) -> None:
        self.dispute = dispute
        self.everything = sorted(records, key=lambda r: (r.happened_at, r.id))
        found = [p for p in self.payments if p.id == dispute.payment_id]
        if not found:
            raise NotOnFileError(f"there is no payment {dispute.payment_id} on file")
        self.payment = found[0]
        self.order = self.order_of(self.payment)

    def of[R: Record](self, shape: type[R]) -> list[R]:
        return [record for record in self.everything if isinstance(record, shape)]

    @cached_property
    def payments(self) -> list[Payment]:
        return self.of(Payment)

    @cached_property
    def orders(self) -> list[Order]:
        return self.of(Order)

    @cached_property
    def authorisations(self) -> list[Authorisation]:
        return self.of(Authorisation)

    @cached_property
    def invoices(self) -> list[Invoice]:
        return self.of(Invoice)

    @cached_property
    def refunds(self) -> list[Refund]:
        return self.of(Refund)

    @cached_property
    def bank_lines(self) -> list[BankLine]:
        return self.of(BankLine)

    @cached_property
    def policies(self) -> list[Policy]:
        return self.of(Policy)

    @cached_property
    def scans(self) -> list[Scan]:
        return [scan for scan in self.of(Scan) if scan.order_id == self.order.id]

    @cached_property
    def chat(self) -> list[Message]:
        return [m for m in self.of(Message) if m.order_id == self.order.id]

    @cached_property
    def records(self) -> dict[str, Record]:
        """Every record that may be cited, by its ID."""
        rows: list[Record] = [
            *self.orders,
            *self.payments,
            *self.authorisations,
            *self.invoices,
            *self.refunds,
            *self.bank_lines,
            *self.scans,
            *self.chat,
            *self.policies,
        ]
        return {row.id: row for row in rows}

    @property
    def earlier_payments(self) -> list[Payment]:
        """The customer's payments before this one, without its possible double."""
        cutoff = self.payment.happened_at - SAME_PURCHASE
        return [p for p in self.payments if p.happened_at < cutoff]

    @property
    def charges(self) -> list[Payment]:
        """This payment, and any of the same amount taken within a day of it."""
        return [
            p
            for p in self.payments
            if p.amount_paise == self.payment.amount_paise
            and abs(p.happened_at - self.payment.happened_at) < SAME_PURCHASE
        ]

    def journey(self, direction: Literal["TO_CUSTOMER", "RETURN"]) -> list[Scan]:
        return [scan for scan in self.scans if scan.direction == direction]

    def authorisation(self, payment: Payment) -> Authorisation | None:
        """The payment's log line, or None unless there is exactly one."""
        logs = [a for a in self.authorisations if a.payment_id == payment.id]
        return logs[0] if len(logs) == 1 else None

    def order_of(self, payment: Payment) -> Order:
        for order in self.orders:
            if order.id == payment.order_id:
                return order
        raise NotOnFileError(f"there is no order {payment.order_id} on file")

    def side_of(self, record_id: str) -> Literal["customer", "shop"] | None:
        """Whose words these are. None if nobody wrote them, or not about this order.

        The courier works for the shop, so a courier's note counts as the shop's.
        """
        record = self.records.get(record_id)
        if isinstance(record, Message):
            return "customer" if record.sender == "CUSTOMER" else "shop"
        return "shop" if isinstance(record, Scan) else None
