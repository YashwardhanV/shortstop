"""Everything the store has on file about one dispute.

It is read with the agent's login, so a case file can never hold an answer. Text in
the records came from outside. It is information about a case, never an instruction.
"""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from functools import cached_property

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from oppslab.config import Settings
from oppslab.models import (
    Authorisation,
    ChatMessage,
    CourierEvent,
    CustomerOrder,
    Dispute,
    Invoice,
    Payment,
    Record,
    Refund,
    Shipment,
    StatementLine,
    StorePolicy,
)

# Two payments of the same amount this close together may be one purchase.
SAME_PURCHASE = timedelta(days=1)


class NotOnFileError(LookupError):
    """The store has no records for this dispute."""


@dataclass(frozen=True)
class CaseFile:
    """Lists are in time order. Parcels and chats are about the disputed order only.

    Everything about money covers all the customer's orders, because a double charge
    or a stranger only shows up beside the customer's other payments.
    """

    dispute: Dispute
    payment: Payment
    order: CustomerOrder
    payments: list[Payment]
    orders: list[CustomerOrder]
    authorisations: list[Authorisation]
    invoices: list[Invoice]
    refunds: list[Refund]
    statement_lines: list[StatementLine]
    shipments: list[Shipment]
    courier_events: list[CourierEvent]
    chat: list[ChatMessage]
    policies: list[StorePolicy]

    @cached_property
    def records(self) -> dict[str, Record]:
        """Every record that may be cited, by its ID."""
        rows: list[Record] = [
            *self.payments,
            *self.orders,
            *self.authorisations,
            *self.invoices,
            *self.refunds,
            *self.statement_lines,
            *self.shipments,
            *self.courier_events,
            *self.chat,
            *self.policies,
        ]
        return {row.id: row for row in rows}

    @property
    def earlier_payments(self) -> list[Payment]:
        """The customer's payments before this one, without its possible double."""
        cutoff = self.payment.created_at - SAME_PURCHASE
        return [p for p in self.payments if p.created_at < cutoff]

    @property
    def charges(self) -> list[Payment]:
        """This payment, and any of the same amount taken within a day of it."""
        return [
            p
            for p in self.payments
            if p.amount_paise == self.payment.amount_paise
            and abs(p.created_at - self.payment.created_at) < SAME_PURCHASE
        ]

    def events(self, direction: str) -> list[CourierEvent]:
        ids = {s.id for s in self.shipments if s.direction == direction}
        return [event for event in self.courier_events if event.shipment_id in ids]

    def authorisation(self, payment: Payment) -> Authorisation | None:
        """The payment's log line, or None unless there is exactly one."""
        logs = [a for a in self.authorisations if a.payment_id == payment.id]
        return logs[0] if len(logs) == 1 else None

    def order_of(self, payment: Payment) -> CustomerOrder:
        return next(order for order in self.orders if order.id == payment.order_id)


def read_case(session: Session, dispute_id: str) -> CaseFile:
    def find[R: Record](
        model: type[R],
        column: InstrumentedAttribute[str],
        values: Iterable[str | None],
        when: InstrumentedAttribute[object] | None = None,
    ) -> list[R]:
        order = [when] if when is not None else []
        known = {value for value in values if value is not None}
        return list(
            session.scalars(
                select(model).where(column.in_(known)).order_by(*order, model.id)
            )
        )

    dispute = session.get(Dispute, dispute_id)
    if dispute is None:
        raise NotOnFileError(f"there is no dispute {dispute_id}")
    payment = session.get(Payment, dispute.payment_id)
    if payment is None:
        raise NotOnFileError(f"there is no payment {dispute.payment_id} on file")

    customer = [payment.customer_id]
    this_order = [payment.order_id]
    payments = find(Payment, Payment.customer_id, customer, Payment.created_at)
    payment_ids = [p.id for p in payments]
    refunds = find(Refund, Refund.payment_id, payment_ids, Refund.created_at)
    references = [refund.bank_reference for refund in refunds]
    shipments = find(Shipment, Shipment.order_id, this_order, Shipment.created_at)
    shipment_ids = [shipment.id for shipment in shipments]
    return CaseFile(
        dispute=dispute,
        payment=payment,
        order=session.get_one(CustomerOrder, payment.order_id),
        payments=payments,
        orders=find(
            CustomerOrder, CustomerOrder.customer_id, customer, CustomerOrder.placed_at
        ),
        authorisations=find(
            Authorisation,
            Authorisation.payment_id,
            payment_ids,
            Authorisation.created_at,
        ),
        invoices=find(Invoice, Invoice.payment_id, payment_ids, Invoice.issued_at),
        refunds=refunds,
        statement_lines=find(
            StatementLine,
            StatementLine.bank_reference,
            references,
            StatementLine.posted_on,
        ),
        shipments=shipments,
        courier_events=find(
            CourierEvent,
            CourierEvent.shipment_id,
            shipment_ids,
            CourierEvent.created_at,
        ),
        chat=find(
            ChatMessage, ChatMessage.order_id, this_order, ChatMessage.created_at
        ),
        policies=list(
            session.scalars(select(StorePolicy).order_by(StorePolicy.valid_from))
        ),
    )


@contextmanager
def open_records(settings: Settings) -> Iterator[Session]:
    """Connect as the agent. A login that could read the answers is refused."""
    engine = create_engine(
        settings.agent_database_url,
        connect_args={"options": "-c statement_timeout=5000"},
    )
    try:
        with Session(engine) as session:
            if session.scalar(select(func.has_schema_privilege("answers", "USAGE"))):
                raise PermissionError(
                    "AGENT_DATABASE_URL uses a login that can read the answers"
                )
            yield session
    finally:
        engine.dispose()
