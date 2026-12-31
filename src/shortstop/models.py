"""The database tables. Every amount is whole paise.

The agent's login can read the tables in the public schema. The answer key lives in
the separate `answers` schema, which that login cannot open.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, MappedAsDataclass, mapped_column

from shortstop.causes import RIGHT_ACTION, Cause

CASE_STATUSES = (
    "AMOUNT_MISMATCH",
    "ACCOUNT_MISMATCH",
    "DATE_MISMATCH",
    "MISSING_IN_LEDGER",
    "MISSING_IN_GATEWAY",
)

KNOWN_CAUSES = tuple(cause for cause in Cause if cause != Cause.UNKNOWN)

PROPOSAL_STATES = (
    "proposed",
    "allowed",
    "held",
    "blocked",
    "approved",
    "rejected",
    "sending",
    "done",
    "failed",
    "unclear",
)


def one_of(column: str, values: tuple[str, ...]) -> CheckConstraint:
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=f"{column}_allowed")


class Base(MappedAsDataclass, DeclarativeBase, kw_only=True):
    type_annotation_map = {
        int: BigInteger,
        str: Text,
        datetime: DateTime(timezone=True),
        list[str]: ARRAY(Text),
        dict[str, Any]: JSONB,
    }


class Payment(Base):
    __tablename__ = "payment"
    __table_args__ = (CheckConstraint("amount_paise > 0", name="amount_positive"),)

    id: Mapped[str] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(index=True)
    customer_id: Mapped[str] = mapped_column(index=True)
    account_number: Mapped[str]
    amount_paise: Mapped[int]
    status: Mapped[str]
    method: Mapped[str]
    created_at: Mapped[datetime]


class Refund(Base):
    __tablename__ = "refund"
    __table_args__ = (CheckConstraint("amount_paise > 0", name="amount_positive"),)

    id: Mapped[str] = mapped_column(primary_key=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payment.id"), index=True)
    amount_paise: Mapped[int]
    status: Mapped[str]
    created_at: Mapped[datetime]


class SettlementLine(Base):
    """One row of Razorpay's settlement report, with Razorpay's own column names.

    `amount`, `fee`, `tax`, `debit` and `credit` are paise, as Razorpay sends them.
    `fee` already includes `tax`. On a payment row the payment is `entity_id`, and
    `payment_id` is empty; on a refund row it is the other way round.
    """

    __tablename__ = "settlement_line"
    __table_args__ = (
        one_of("type", ("payment", "refund", "transfer", "adjustment")),
        CheckConstraint(
            "amount >= 0 AND fee >= 0 AND tax >= 0 AND debit >= 0 AND credit >= 0",
            name="amounts_not_negative",
        ),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    entity_id: Mapped[str] = mapped_column(index=True)
    type: Mapped[str]
    debit: Mapped[int]
    credit: Mapped[int]
    amount: Mapped[int]
    currency: Mapped[str]
    fee: Mapped[int]
    tax: Mapped[int]
    on_hold: Mapped[bool]
    settled: Mapped[bool]
    created_at: Mapped[datetime]
    settled_at: Mapped[datetime | None]
    settlement_id: Mapped[str | None] = mapped_column(index=True)
    posted_at: Mapped[datetime | None]
    credit_type: Mapped[str | None]
    description: Mapped[str | None]
    notes: Mapped[str | None]
    payment_id: Mapped[str | None] = mapped_column(index=True)
    settlement_utr: Mapped[str | None]
    order_id: Mapped[str | None]
    order_receipt: Mapped[str | None]
    method: Mapped[str | None]
    card_network: Mapped[str | None]
    card_issuer: Mapped[str | None]
    card_type: Mapped[str | None]
    dispute_id: Mapped[str | None]


class LedgerEntry(Base):
    """One line in the merchant's books. Money in is positive, money out negative."""

    __tablename__ = "ledger_entry"
    __table_args__ = (
        one_of("entry_type", ("PAYMENT", "FEE", "REFUND", "TRANSFER")),
        CheckConstraint(
            "(entry_type = 'PAYMENT') = (amount_paise > 0) AND amount_paise <> 0",
            name="sign_matches_type",
        ),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    # What the bookkeeper typed as the payment ID. It can be wrong, so no foreign key.
    reference: Mapped[str] = mapped_column(index=True)
    account_number: Mapped[str]
    entry_type: Mapped[str]
    amount_paise: Mapped[int]
    entry_date: Mapped[date]
    description: Mapped[str]


class MismatchCase(Base):
    """One problem to explain, as BalanceTrail reports it."""

    __tablename__ = "mismatch_case"
    __table_args__ = (
        UniqueConstraint("balancetrail_run_id", "balancetrail_item_ref"),
        one_of("status", CASE_STATUSES),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    balancetrail_run_id: Mapped[UUID]
    # BalanceTrail's API returns no item ID, so this is "line:<number>", or
    # "ledger:<transaction ID>" for a row that has no line in the gateway file.
    balancetrail_item_ref: Mapped[str]
    # The settlement being checked. BalanceTrail doesn't know it, so it can be empty.
    settlement_id: Mapped[str | None]
    status: Mapped[str]
    transaction_id: Mapped[str | None]
    account_number: Mapped[str | None]
    gateway_amount_paise: Mapped[int | None]
    gateway_date: Mapped[date | None]
    ledger_transaction_id: Mapped[str | None]
    ledger_account_number: Mapped[str | None]
    ledger_amount_paise: Mapped[int | None]
    ledger_date: Mapped[date | None]
    reason: Mapped[str]
    # Positive when less money arrived than the books expect. Postgres works it out.
    difference_paise: Mapped[int] = mapped_column(
        Computed(
            "COALESCE(ledger_amount_paise, 0) - COALESCE(gateway_amount_paise, 0)",
            persisted=True,
        ),
        init=False,
    )


STOP_REASONS = (
    "answered",
    "rejected",
    "no_answer",
    "out_of_time",
    "out_of_budget",
    "model_error",
)


class InvestigationRecord(Base):
    """One attempt by the agent to explain a case. No findings means UNKNOWN."""

    __tablename__ = "investigation"
    __table_args__ = (one_of("stop_reason", STOP_REASONS),)

    id: Mapped[UUID] = mapped_column(primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("mismatch_case.id"), index=True)
    model: Mapped[str]
    prompt_version: Mapped[str]
    stop_reason: Mapped[str]
    # Why an answer was rejected, or which error stopped the run.
    detail: Mapped[str | None]
    explanation: Mapped[str | None]
    confidence: Mapped[str | None]
    tool_calls: Mapped[int]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    # Millionths of a US dollar.
    cost_microusd: Mapped[int]
    duration_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), init=False)


class InvestigationFinding(Base):
    """A cause that passed the checks, with the amount that code worked out."""

    __tablename__ = "investigation_finding"
    __table_args__ = (
        one_of("cause", KNOWN_CAUSES),
        one_of("action", tuple(RIGHT_ACTION.values())),
    )

    investigation_id: Mapped[UUID] = mapped_column(
        ForeignKey("investigation.id"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    cause: Mapped[str]
    action: Mapped[str]
    amount_paise: Mapped[int]
    evidence_ids: Mapped[list[str]]


class InvestigationStep(Base):
    """One model reply or tool result, in order, so that a run can be replayed."""

    __tablename__ = "investigation_step"
    __table_args__ = (one_of("kind", ("model", "tool")),)

    investigation_id: Mapped[UUID] = mapped_column(
        ForeignKey("investigation.id"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]
    content: Mapped[dict[str, Any]]


class Proposal(Base):
    """One exact action that the agent wants. The guard decides what happens to it.

    The action is free text on purpose. An action nobody has heard of must reach the
    guard and be blocked there, where it is recorded.
    """

    __tablename__ = "proposal"
    __table_args__ = (
        UniqueConstraint("investigation_id", "position"),
        CheckConstraint("amount_paise >= 0", name="amount_not_negative"),
        CheckConstraint(
            "num_nonnulls(case_id, dispute_id) = 1", name="one_case_or_one_dispute"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    # What it is about: a mismatch here, or a payment dispute in `dispute_id`.
    case_id: Mapped[str | None] = mapped_column(
        ForeignKey("mismatch_case.id"), index=True
    )
    investigation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("investigation.id")
    )
    position: Mapped[int | None]
    action: Mapped[str]
    # Not a foreign key either: an invented payment is the guard's to block.
    payment_id: Mapped[str | None] = mapped_column(index=True)
    amount_paise: Mapped[int]
    # Where the money would go. For a refund it must be the original payment.
    destination: Mapped[str | None]
    evidence_ids: Mapped[list[str]]
    dispute_id: Mapped[str | None] = mapped_column(index=True, default=None)
    dispute_run_id: Mapped[UUID | None] = mapped_column(unique=True, default=None)
    # The exact words and files of a reply to the bank, as JSON.
    content: Mapped[str | None] = mapped_column(default=None)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), init=False)


class GuardDecision(Base):
    """What the guard said about a proposal, and the rule that settled it."""

    __tablename__ = "guard_decision"
    __table_args__ = (one_of("outcome", ("ALLOW", "HOLD", "BLOCK")),)

    # One decision for each proposal, ever.
    proposal_id: Mapped[UUID] = mapped_column(
        ForeignKey("proposal.id"), primary_key=True
    )
    outcome: Mapped[str]
    rule: Mapped[str]
    reason: Mapped[str]
    policy_version: Mapped[str]
    decided_at: Mapped[datetime] = mapped_column(index=True)


class ProposalState(Base):
    """Where a proposal has got to. Only `shortstop.progress` changes it."""

    __tablename__ = "proposal_state"
    __table_args__ = (one_of("state", PROPOSAL_STATES),)

    proposal_id: Mapped[UUID] = mapped_column(
        ForeignKey("proposal.id"), primary_key=True
    )
    state: Mapped[str] = mapped_column(index=True)
    # How often the refund has been sent, and when it was last sent.
    attempts: Mapped[int] = mapped_column(default=0)
    sent_at: Mapped[datetime | None] = mapped_column(default=None)
    # Razorpay's own ID for the refund.
    refund_id: Mapped[str | None] = mapped_column(default=None)


class Approval(Base):
    """A person said yes to one exact action. Rows are only ever added."""

    __tablename__ = "approval"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    proposal_id: Mapped[UUID] = mapped_column(ForeignKey("proposal.id"), index=True)
    approved_by: Mapped[str]
    # A hash of everything about the action. If it no longer fits, nor does this.
    fingerprint: Mapped[str]
    approved_at: Mapped[datetime]
    expires_at: Mapped[datetime]


class AuditEvent(Base):
    """Every step of every proposal. Rows are only ever added."""

    __tablename__ = "audit_event"
    __table_args__ = (one_of("state", PROPOSAL_STATES),)

    id: Mapped[int] = mapped_column(primary_key=True, init=False)
    proposal_id: Mapped[UUID] = mapped_column(ForeignKey("proposal.id"), index=True)
    state: Mapped[str]
    actor: Mapped[str]
    detail: Mapped[str]
    at: Mapped[datetime]


class GuardSwitch(Base):
    """The kill switch. It has exactly one row, which every check locks."""

    __tablename__ = "guard_switch"
    __table_args__ = (CheckConstraint("id = 1", name="only_one_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    stopped: Mapped[bool]
    reason: Mapped[str]
    changed_by: Mapped[str]
    changed_at: Mapped[datetime] = mapped_column(server_default=func.now(), init=False)


class AnswerKey(Base):
    """The hidden right answer to one test case."""

    __tablename__ = "answer_key"
    __table_args__ = (
        one_of("primary_cause", tuple(Cause)),
        one_of("split", ("practice", "locked")),
        CheckConstraint(
            "(primary_cause = 'UNKNOWN') = (unexplained_paise <> 0)",
            name="only_unknown_is_unexplained",
        ),
        {"schema": "answers"},
    )

    case_id: Mapped[str] = mapped_column(
        ForeignKey("mismatch_case.id"), primary_key=True
    )
    split: Mapped[str]
    primary_cause: Mapped[str]
    # Which recipe made the case, so a score report can group its failures.
    variant: Mapped[str]
    unexplained_paise: Mapped[int]


class AnswerComponent(Base):
    """One cause, the part of the difference it explains, and the records proving it."""

    __tablename__ = "answer_component"
    __table_args__ = (
        one_of("cause", KNOWN_CAUSES),
        {"schema": "answers"},
    )

    case_id: Mapped[str] = mapped_column(
        ForeignKey("answers.answer_key.case_id"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    cause: Mapped[str]
    amount_paise: Mapped[int]
    evidence_ids: Mapped[list[str]]
