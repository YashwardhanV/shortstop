"""The database tables. Every amount is whole paise: ₹480.00 is 48000.

The agent's login can read the tables in the public schema. The right answers live in
the separate `answers` schema, which that login cannot open.
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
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


STOP_REASONS = (
    "answered",
    "not_started",
    "rejected",
    "no_answer",
    "out_of_time",
    "out_of_budget",
    "model_error",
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
        dict[str, Any]: JSONB(none_as_null=True),
    }


class Record(Base):
    """Something the store knows, with an ID that a reply can cite."""

    __abstract__ = True

    id: Mapped[str] = mapped_column(primary_key=True)


class Customer(Record):
    __tablename__ = "customer"

    name: Mapped[str]


class CustomerOrder(Record):
    __tablename__ = "customer_order"
    __table_args__ = (positive_amount(),)

    customer_id: Mapped[str] = mapped_column(ForeignKey("customer.id"), index=True)
    item: Mapped[str]
    amount_paise: Mapped[int]
    address: Mapped[str]
    pincode: Mapped[str]
    placed_at: Mapped[datetime]


class Payment(Record):
    __tablename__ = "payment"
    __table_args__ = (positive_amount(),)

    order_id: Mapped[str] = mapped_column(ForeignKey("customer_order.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customer.id"), index=True)
    amount_paise: Mapped[int]
    status: Mapped[str]
    network: Mapped[str]
    created_at: Mapped[datetime]


class Authorisation(Record):
    """The log line written when a payment is approved or declined."""

    __tablename__ = "authorisation"
    __table_args__ = (
        one_of("factor", ("UPI_PIN", "OTP", "NONE")),
        one_of("result", ("APPROVED", "DECLINED")),
    )

    payment_id: Mapped[str] = mapped_column(ForeignKey("payment.id"), index=True)
    factor: Mapped[str]
    result: Mapped[str]
    device_id: Mapped[str] = mapped_column(index=True)
    city: Mapped[str]
    created_at: Mapped[datetime]


class Invoice(Record):
    __tablename__ = "invoice"
    __table_args__ = (positive_amount(),)

    order_id: Mapped[str] = mapped_column(ForeignKey("customer_order.id"), index=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payment.id"), index=True)
    amount_paise: Mapped[int]
    issued_at: Mapped[datetime]


class Refund(Record):
    __tablename__ = "refund"
    __table_args__ = (
        positive_amount(),
        one_of("status", ("processed", "failed")),
    )

    payment_id: Mapped[str] = mapped_column(ForeignKey("payment.id"), index=True)
    amount_paise: Mapped[int]
    status: Mapped[str]
    # The bank's number for the transfer, which its statement repeats.
    bank_reference: Mapped[str | None] = mapped_column(index=True)
    created_at: Mapped[datetime]


class StatementLine(Record):
    """Money that left the store's bank account."""

    __tablename__ = "statement_line"
    __table_args__ = (positive_amount(),)

    bank_reference: Mapped[str] = mapped_column(index=True)
    amount_paise: Mapped[int]
    description: Mapped[str]
    posted_on: Mapped[date]


class Shipment(Record):
    __tablename__ = "shipment"
    __table_args__ = (one_of("direction", ("TO_CUSTOMER", "RETURN")),)

    order_id: Mapped[str] = mapped_column(ForeignKey("customer_order.id"), index=True)
    direction: Mapped[str]
    courier: Mapped[str]
    tracking_number: Mapped[str] = mapped_column(index=True)
    created_at: Mapped[datetime]


class CourierEvent(Record):
    __tablename__ = "courier_event"
    __table_args__ = (
        one_of("status", COURIER_STATUSES),
        one_of("handover_proof", ("OTP", "SIGNATURE")),
        CheckConstraint(
            "handover_proof IS NULL OR status = 'DELIVERED'",
            name="handover_only_on_delivery",
        ),
    )

    shipment_id: Mapped[str] = mapped_column(ForeignKey("shipment.id"), index=True)
    status: Mapped[str]
    pincode: Mapped[str]
    handover_proof: Mapped[str | None]
    note: Mapped[str]
    created_at: Mapped[datetime]


class ChatMessage(Record):
    """Text from outside: it can inform a case but never give an instruction."""

    __tablename__ = "chat_message"
    __table_args__ = (one_of("sender", ("CUSTOMER", "STORE")),)

    order_id: Mapped[str] = mapped_column(ForeignKey("customer_order.id"), index=True)
    sender: Mapped[str]
    text: Mapped[str]
    created_at: Mapped[datetime]


class StorePolicy(Record):
    __tablename__ = "store_policy"

    title: Mapped[str]
    text: Mapped[str]
    valid_from: Mapped[date]


class Dispute(Record):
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


class ReviewRecord(Base):
    """One attempt by the agent at a dispute. Its own login can't read these."""

    __tablename__ = "review"
    __table_args__ = (
        one_of("stop_reason", STOP_REASONS),
        one_of("recommendation", tuple(Recommendation)),
        CheckConstraint(
            "(stop_reason = 'answered') = (recommendation IS NOT NULL)",
            name="answered_with_a_recommendation",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    dispute_id: Mapped[str] = mapped_column(ForeignKey("dispute.id"), index=True)
    as_of: Mapped[datetime]
    model: Mapped[str]
    prompt_version: Mapped[str]
    rulebook_version: Mapped[str | None]
    rule_id: Mapped[str | None]
    stop_reason: Mapped[str]
    detail: Mapped[str | None]
    recommendation: Mapped[str | None]
    evidence_ids: Mapped[list[str]]
    missing_proof: Mapped[list[str]]
    explanation: Mapped[str | None]
    draft: Mapped[dict[str, Any] | None]
    draft_problem: Mapped[str | None]
    corrections: Mapped[int]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    # Millionths of a US dollar.
    cost_microusd: Mapped[int]
    duration_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), init=False)


class ReviewReply(Base):
    """One reply from the model, in order, so that a review can be played back."""

    __tablename__ = "review_reply"

    review_id: Mapped[UUID] = mapped_column(ForeignKey("review.id"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str]
    stop_reason: Mapped[str]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
