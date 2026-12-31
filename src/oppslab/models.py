"""OppsLab's tables. They live beside Shortstop's, in a schema of their own.

The agent's login can read the disputes and the records. The answers are in the same
hidden `answers` schema as Shortstop's, which that login can't open.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from oppslab.rulebook import Proof, Reason
from shortstop.models import Base, one_of

CHOICES = ("FIGHT", "ACCEPT", "MORE_PROOF")
RECORD_KINDS = ("customer", *Proof)


class Dispute(Base):
    """A customer asked their bank to take a payment back."""

    __tablename__ = "dispute"
    __table_args__ = (
        one_of("reason", tuple(Reason)),
        one_of("method", ("card", "upi")),
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        {"schema": "oppslab"},
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    payment_id: Mapped[str] = mapped_column(index=True)
    # These four are empty for a dispute that came straight from Razorpay.
    order_id: Mapped[str | None]
    customer_id: Mapped[str | None] = mapped_column(index=True)
    reason: Mapped[str | None]
    method: Mapped[str | None]
    amount_paise: Mapped[int]
    amount_deducted_paise: Mapped[int]
    # Razorpay's own code. In test mode it doesn't say what the complaint is.
    reason_code: Mapped[str]
    phase: Mapped[str]
    status: Mapped[str]
    respond_by: Mapped[datetime]
    created_at: Mapped[datetime]


class ProofRecord(Base):
    """Something the shop has on file: an invoice, a parcel, a chat, a login."""

    __tablename__ = "proof_record"
    __table_args__ = (one_of("kind", RECORD_KINDS), {"schema": "oppslab"})

    id: Mapped[str] = mapped_column(primary_key=True)
    customer_id: Mapped[str] = mapped_column(index=True)
    kind: Mapped[str]
    happened_at: Mapped[datetime]
    details: Mapped[dict[str, Any]]


STOP_REASONS = (
    "decided",
    "deadline_passed",
    "no_reason",
    "rejected",
    "reply_rejected",
    "no_answer",
    "out_of_time",
    "out_of_budget",
    "model_error",
)


class DisputeRunRecord(Base):
    """One attempt by the agent to deal with a dispute."""

    __tablename__ = "dispute_run"
    __table_args__ = (
        one_of("choice", CHOICES),
        one_of("model_choice", CHOICES),
        one_of("stop_reason", STOP_REASONS),
        {"schema": "oppslab"},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    dispute_id: Mapped[str] = mapped_column(
        ForeignKey("oppslab.dispute.id"), index=True
    )
    model: Mapped[str]
    prompt_version: Mapped[str]
    rulebook_version: Mapped[str]
    # After code has had its say. Empty when the agent could not decide.
    choice: Mapped[str | None]
    model_choice: Mapped[str | None]
    stop_reason: Mapped[str]
    detail: Mapped[str | None]
    why: Mapped[str | None]
    evidence_ids: Mapped[list[str]]
    missing: Mapped[list[str]]
    reply: Mapped[str | None]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_microusd: Mapped[int]
    duration_ms: Mapped[int]
    # Every model reply and lookup, in order.
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), init=False)


class ProofFile(Base):
    """A picture of one record, exactly as it goes to the bank."""

    __tablename__ = "proof_file"
    __table_args__ = ({"schema": "oppslab"},)

    # A hash of the picture, so that a changed picture can't take its place.
    sha256: Mapped[str] = mapped_column(primary_key=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("oppslab.proof_record.id"))
    image: Mapped[bytes]


class Draft(Base):
    """How far a reply has got at Razorpay before anybody has approved it."""

    __tablename__ = "draft"
    __table_args__ = ({"schema": "oppslab"},)

    proposal_id: Mapped[UUID] = mapped_column(
        ForeignKey("proposal.id"), primary_key=True
    )
    # Razorpay's document ID for each uploaded file, by the file's hash.
    documents: Mapped[dict[str, Any]]
    saved_at: Mapped[datetime | None]


class DisputeAnswer(Base):
    """The hidden right answer to one test dispute."""

    __tablename__ = "dispute_answer"
    __table_args__ = (
        one_of("choice", CHOICES),
        one_of("split", ("practice", "locked")),
        {"schema": "answers"},
    )

    dispute_id: Mapped[str] = mapped_column(
        ForeignKey("oppslab.dispute.id"), primary_key=True
    )
    split: Mapped[str]
    choice: Mapped[str]
    variant: Mapped[str]
    evidence_ids: Mapped[list[str]]
