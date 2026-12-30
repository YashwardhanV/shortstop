"""The database tables. Every amount is whole paise: ₹480.00 is 48000.

The agent's login can read the tables in the public schema. The right answers live in
the separate `answers` schema, which that login cannot open.
"""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, MappedAsDataclass, mapped_column

from oppslab.rulebook import Reason

# Razorpay's own values: https://razorpay.com/docs/api/disputes/entity
DISPUTE_STATUSES = ("open", "under_review", "won", "lost", "closed")
DISPUTE_PHASES = ("fraud", "retrieval", "chargeback", "pre_arbitration", "arbitration")

COURIER_STATUSES = (
    "PICKED_UP",
    "IN_TRANSIT",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "LOST",
    "RETURNED_TO_SENDER",
)


class Recommendation(StrEnum):
    """What the store should do about a dispute."""

    FIGHT = "FIGHT"
    ACCEPT = "ACCEPT"
    NEEDS_PROOF = "NEEDS_PROOF"


def one_of(column: str, values: tuple[str, ...]) -> CheckConstraint:
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=f"{column}_allowed")


def positive_amount() -> CheckConstraint:
    return CheckConstraint("amount_paise > 0", name="amount_positive")


class Base(MappedAsDataclass, DeclarativeBase, kw_only=True):
    type_annotation_map = {
        int: BigInteger,
        str: Text,
        datetime: DateTime(timezone=True),
        list[str]: ARRAY(Text),
    }


class Customer(Base):
    __tablename__ = "customer"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]


class CustomerOrder(Base):
    __tablename__ = "customer_order"
    __table_args__ = (positive_amount(),)

    id: Mapped[str] = mapped_column(primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customer.id"), index=True)
    item: Mapped[str]
    amount_paise: Mapped[int]
    address: Mapped[str]
    pincode: Mapped[str]
    placed_at: Mapped[datetime]


class Payment(Base):
    __tablename__ = "payment"
    __table_args__ = (positive_amount(),)

    id: Mapped[str] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("customer_order.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customer.id"), index=True)
    amount_paise: Mapped[int]
    status: Mapped[str]
    network: Mapped[str]
    created_at: Mapped[datetime]


class Authorisation(Base):
    """The log line written when a payment is approved or declined."""

    __tablename__ = "authorisation"
    __table_args__ = (
        one_of("factor", ("UPI_PIN", "OTP", "NONE")),
        one_of("result", ("APPROVED", "DECLINED")),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payment.id"), index=True)
    factor: Mapped[str]
    result: Mapped[str]
    device_id: Mapped[str] = mapped_column(index=True)
    city: Mapped[str]
    created_at: Mapped[datetime]


class Invoice(Base):
    __tablename__ = "invoice"
    __table_args__ = (positive_amount(),)

    id: Mapped[str] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("customer_order.id"), index=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payment.id"), index=True)
    amount_paise: Mapped[int]
    issued_at: Mapped[datetime]


class Refund(Base):
    __tablename__ = "refund"
    __table_args__ = (
        positive_amount(),
        one_of("status", ("processed", "failed")),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payment.id"), index=True)
    amount_paise: Mapped[int]
    status: Mapped[str]
    # The bank's number for the transfer, which its statement repeats.
    bank_reference: Mapped[str | None] = mapped_column(index=True)
    created_at: Mapped[datetime]


class StatementLine(Base):
    """Money that left the store's bank account."""

    __tablename__ = "statement_line"
    __table_args__ = (positive_amount(),)

    id: Mapped[str] = mapped_column(primary_key=True)
    bank_reference: Mapped[str] = mapped_column(index=True)
    amount_paise: Mapped[int]
    description: Mapped[str]
    posted_on: Mapped[date]


class Shipment(Base):
    __tablename__ = "shipment"
    __table_args__ = (one_of("direction", ("TO_CUSTOMER", "RETURN")),)

    id: Mapped[str] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("customer_order.id"), index=True)
    direction: Mapped[str]
    courier: Mapped[str]
    tracking_number: Mapped[str] = mapped_column(index=True)
    created_at: Mapped[datetime]


class CourierEvent(Base):
    __tablename__ = "courier_event"
    __table_args__ = (
        one_of("status", COURIER_STATUSES),
        one_of("handover_proof", ("OTP", "SIGNATURE")),
        CheckConstraint(
            "handover_proof IS NULL OR status = 'DELIVERED'",
            name="handover_only_on_delivery",
        ),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    shipment_id: Mapped[str] = mapped_column(ForeignKey("shipment.id"), index=True)
    status: Mapped[str]
    pincode: Mapped[str]
    handover_proof: Mapped[str | None]
    note: Mapped[str]
    created_at: Mapped[datetime]


class ChatMessage(Base):
    """Text from outside: it can inform a case but never give an instruction."""

    __tablename__ = "chat_message"
    __table_args__ = (one_of("sender", ("CUSTOMER", "STORE")),)

    id: Mapped[str] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("customer_order.id"), index=True)
    sender: Mapped[str]
    text: Mapped[str]
    created_at: Mapped[datetime]


class StorePolicy(Base):
    __tablename__ = "store_policy"

    id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    text: Mapped[str]
    valid_from: Mapped[date]


class Dispute(Base):
    """A dispute, invented or read from Razorpay.

    `payment_id` isn't a foreign key, because the payments behind Razorpay's own test
    disputes aren't in this database. Those are also the only ones that can arrive
    without a network and code.
    """

    __tablename__ = "dispute"
    __table_args__ = (
        positive_amount(),
        CheckConstraint("amount_deducted_paise >= 0", name="deducted_not_negative"),
        one_of("status", DISPUTE_STATUSES),
        one_of("phase", DISPUTE_PHASES),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    payment_id: Mapped[str] = mapped_column(index=True)
    amount_paise: Mapped[int]
    currency: Mapped[str]
    amount_deducted_paise: Mapped[int]
    network: Mapped[str | None]
    # The network's own code, such as 1064. The rulebook goes by this one.
    gateway_code: Mapped[str | None]
    reason_code: Mapped[str]
    reason_description: Mapped[str | None]
    status: Mapped[str]
    phase: Mapped[str]
    created_at: Mapped[datetime]
    respond_by: Mapped[datetime]


class DisputeAnswer(Base):
    """The right answer to an invented dispute. The agent must never see this."""

    __tablename__ = "dispute_answer"
    __table_args__ = (
        one_of("split", ("practice", "locked")),
        one_of("reason", tuple(Reason)),
        one_of("recommendation", tuple(Recommendation)),
        CheckConstraint(
            "(recommendation = 'NEEDS_PROOF') = (cardinality(missing_proof) > 0)",
            name="missing_only_when_proof_is_needed",
        ),
        {"schema": "answers"},
    )

    dispute_id: Mapped[str] = mapped_column(ForeignKey("dispute.id"), primary_key=True)
    split: Mapped[str]
    reason: Mapped[str]
    recommendation: Mapped[str]
    rule_id: Mapped[str]
    variant: Mapped[str]
    evidence_ids: Mapped[list[str]]
    missing_proof: Mapped[list[str]]
