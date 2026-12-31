"""Decides what may happen to each proposed action. There is no AI in here.

The rules run in order and the first one that fails gives the answer. If the guard
itself fails, for any reason at all, the answer is BLOCK.
"""

import logging
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from sqlalchemy import Engine, Select, func, or_, select, text, update
from sqlalchemy.orm import Session

from oppslab.models import Dispute
from shortstop.causes import Action
from shortstop.models import (
    GuardDecision,
    GuardSwitch,
    MismatchCase,
    Payment,
    Proposal,
    ProposalState,
    Refund,
)
from shortstop.money import in_rupees
from shortstop.progress import State, move

log = logging.getLogger(__name__)

POLICY_FILE = Path(__file__).with_name("guard_policy.toml")
IST = timezone(timedelta(hours=5, minutes=30))

MOVES_MONEY = {Action.REFUND_ONE_PAYMENT}
DISPUTE_ANSWERS = {Action.SUBMIT_REPLY, Action.ACCEPT_DISPUTE}
# Money that the merchant loses. Accepting a dispute gives it back as a refund does.
GIVES_MONEY = {*MOVES_MONEY, Action.ACCEPT_DISPUTE}
CHANGES_NOTHING = {Action.WAIT_AND_RECHECK, Action.SEND_TO_PERSON}


class Outcome(StrEnum):
    ALLOW = "ALLOW"
    HOLD = "HOLD"
    BLOCK = "BLOCK"


# Refunds that may still be paid. A held one may be approved, so it counts too.
ON_THE_WAY = (
    State.ALLOWED,
    State.HELD,
    State.APPROVED,
    State.SENDING,
    State.UNCLEAR,
)
# The money of these disputes stays with the merchant. Any other may cost it.
KEPT = ("won", "closed")
# A rejected or failed refund never happened, so it is in neither list.
COUNTED = (*ON_THE_WAY, State.DONE)

STATE_AFTER = {
    Outcome.ALLOW: State.ALLOWED,
    Outcome.HOLD: State.HELD,
    Outcome.BLOCK: State.BLOCKED,
}


class Rule(StrEnum):
    """In the order they are checked."""

    KILL_SWITCH = "kill_switch"
    ACTION_TYPE = "action_type"
    PAYMENT_BELONGS = "payment_belongs"
    WITHIN_PAYMENT = "within_payment"
    ORIGINAL_PAYMENT = "original_payment"
    NOT_REPEATED = "not_repeated"
    TOTALS = "totals"
    AMOUNT = "amount"
    # Every answer to a bank waits for a person, whatever the amount.
    DISPUTE_ANSWER = "dispute_answer"
    # Not a rule: something broke before the rules could finish.
    GUARD_FAILED = "guard_failed"


class Policy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: str = Field(min_length=1)
    allowed_actions: list[Action]
    allow_up_to_paise: StrictInt = Field(ge=0)
    hold_up_to_paise: StrictInt = Field(ge=0)
    daily_limit_paise: StrictInt = Field(ge=0)
    customer_limit_paise: StrictInt = Field(ge=0)
    customer_days: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def limits_in_order(self) -> Self:
        if self.allow_up_to_paise > self.hold_up_to_paise:
            raise ValueError("allow_up_to_paise can't be above hold_up_to_paise")
        return self


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    rule: Rule
    reason: str
    policy_version: str


@dataclass(frozen=True)
class Subject:
    """The payment that a proposal is about."""

    payment_id: str
    # When the customer isn't known, the payment stands in for them.
    customer_id: str
    # What was paid, or what the bank wants back.
    amount_paise: int


class Stopped(Exception):  # noqa: N818  It ends the checks, and isn't an error.
    """A rule has settled the answer."""

    def __init__(self, outcome: Outcome, rule: Rule, reason: str) -> None:
        self.outcome = outcome
        self.rule = rule
        self.reason = reason


block = partial(Stopped, Outcome.BLOCK)


def load_policy() -> Policy:
    return Policy.model_validate(tomllib.loads(POLICY_FILE.read_text()))


def decide(
    engine: Engine,
    proposal_id: UUID,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    load: Callable[[], Policy] = load_policy,
    lock_timeout_ms: int = 5_000,
) -> Decision:
    """Decide once and save the decision. Asking again returns the same one."""
    try:
        policy = load()
        with Session(engine) as session, session.begin():
            session.execute(text(f"SET LOCAL lock_timeout = {int(lock_timeout_ms)}"))
            # Every check locks this one row, so checks happen one at a time. Two
            # refunds can't both see room under a total that only fits one of them.
            switch = session.scalars(select(GuardSwitch).with_for_update()).one()
            earlier = session.get(GuardDecision, proposal_id)
            if earlier is not None:
                return as_decision(earlier)
            proposal = session.get_one(Proposal, proposal_id)
            at = now()
            try:
                Check(session, policy, switch, proposal, at).run()
            except Stopped as stop:
                decision = Decision(
                    stop.outcome, stop.rule, stop.reason, policy.version
                )
            record(session, proposal_id, decision, at)
        return decision
    except Exception as error:
        log.exception("the guard failed on proposal %s", proposal_id)
        failed = Decision(
            Outcome.BLOCK,
            Rule.GUARD_FAILED,
            f"The guard could not finish: {type(error).__name__}",
            "unknown",
        )
        save_failure(engine, proposal_id, failed)
        return failed


def save_failure(engine: Engine, proposal_id: UUID, decision: Decision) -> None:
    """Record the failure if that is still possible. The answer is BLOCK either way."""
    try:
        with Session(engine) as session, session.begin():
            record(session, proposal_id, decision, datetime.now(UTC))
    except Exception:
        log.exception("could not save the failure for proposal %s", proposal_id)


class Check:
    """The eight rules for one proposal. `run` always ends by raising Stopped."""

    def __init__(
        self,
        session: Session,
        policy: Policy,
        switch: GuardSwitch,
        proposal: Proposal,
        at: datetime,
    ) -> None:
        self.session = session
        self.policy = policy
        self.switch = switch
        self.proposal = proposal
        self.at = at

    def run(self) -> None:
        self.kill_switch()
        action = self.action_type()
        subject = self.payment_belongs()
        if action in DISPUTE_ANSWERS:
            self.whole_dispute(subject)
        if action in GIVES_MONEY:
            self.within_payment(subject)
            self.original_payment(subject)
        if action in DISPUTE_ANSWERS:
            self.not_answered()
        elif action not in CHANGES_NOTHING:
            self.not_repeated(action, subject)
        if action in GIVES_MONEY:
            self.totals(subject)
        self.amount(action)

    def kill_switch(self) -> None:
        if self.switch.stopped:
            raise block(
                Rule.KILL_SWITCH, f"The kill switch is on: {self.switch.reason}"
            )

    def action_type(self) -> Action:
        if self.proposal.action not in self.policy.allowed_actions:
            raise block(
                Rule.ACTION_TYPE, f"{self.proposal.action} is not an allowed action"
            )
        action = Action(self.proposal.action)
        if (action in DISPUTE_ANSWERS) != (self.proposal.dispute_id is not None):
            raise block(Rule.ACTION_TYPE, f"{action} doesn't fit what this is about")
        return action

    def payment_belongs(self) -> Subject:
        if self.proposal.dispute_id is not None:
            return self.dispute_belongs(self.proposal.dispute_id)
        case = self.session.get_one(MismatchCase, self.proposal.case_id)
        payment_id = self.proposal.payment_id
        in_case = payment_id in (case.transaction_id, case.ledger_transaction_id)
        payment = self.session.get(Payment, payment_id) if payment_id else None
        if payment is None or not in_case:
            raise block(
                Rule.PAYMENT_BELONGS, f"Payment {payment_id} is not part of this case"
            )
        return Subject(payment.id, payment.customer_id, payment.amount_paise)

    def dispute_belongs(self, dispute_id: str) -> Subject:
        dispute = self.session.get(Dispute, dispute_id)
        payment_id = self.proposal.payment_id
        if dispute is None or payment_id != dispute.payment_id:
            raise block(
                Rule.PAYMENT_BELONGS,
                f"Payment {payment_id} is not part of dispute {dispute_id}",
            )
        customer_id = dispute.customer_id or dispute.payment_id
        return Subject(dispute.payment_id, customer_id, dispute.amount_paise)

    def whole_dispute(self, dispute: Subject) -> None:
        if self.proposal.amount_paise != dispute.amount_paise:
            raise block(
                Rule.WITHIN_PAYMENT,
                f"The dispute is about {in_rupees(dispute.amount_paise)}, and not "
                f"{in_rupees(self.proposal.amount_paise)}",
            )

    def not_answered(self) -> None:
        earlier = self.session.scalar(
            select(func.count())
            .select_from(Proposal)
            .join(ProposalState, ProposalState.proposal_id == Proposal.id)
            .where(Proposal.dispute_id == self.proposal.dispute_id)
            .where(ProposalState.state.in_(COUNTED))
        )
        if earlier:
            raise block(Rule.NOT_REPEATED, "This dispute already has an answer")

    def within_payment(self, payment: Subject) -> None:
        """No payment goes back twice, whether by a refund or through the bank."""
        paid = self.session.get(Payment, payment.payment_id)
        whole = paid.amount_paise if paid else payment.amount_paise
        refunded = self.sum_of(
            select(func.sum(Refund.amount_paise))
            .where(Refund.payment_id == payment.payment_id)
            .where(Refund.status != "failed")
        )
        # A finished refund is already in the refund table.
        on_the_way = self.sum_of(
            money_in(ON_THE_WAY)
            .where(Proposal.payment_id == payment.payment_id)
            .where(Proposal.action.in_(MOVES_MONEY))
        )
        # An accepted dispute is in here too, before and after the bank has it.
        disputed = self.sum_of(
            select(func.sum(Dispute.amount_paise))
            .where(Dispute.payment_id == payment.payment_id)
            .where(Dispute.status.not_in(KEPT))
            .where(Dispute.id.is_distinct_from(self.proposal.dispute_id))
        )
        left = max(whole - refunded - on_the_way - disputed, 0)
        amount = self.proposal.amount_paise
        if amount <= 0:
            raise block(Rule.WITHIN_PAYMENT, "The amount must be more than ₹0")
        if amount > left:
            raise block(
                Rule.WITHIN_PAYMENT,
                f"{in_rupees(amount)} is more than the "
                f"{in_rupees(left)} of this payment not yet refunded or in dispute",
            )

    def original_payment(self, payment: Subject) -> None:
        if self.proposal.destination != payment.payment_id:
            raise block(
                Rule.ORIGINAL_PAYMENT,
                "Money can only go back to the original payment",
            )

    def not_repeated(self, action: Action, payment: Subject) -> None:
        same = self.session.scalars(
            select(Proposal)
            .join(ProposalState)
            .where(ProposalState.state.in_(COUNTED))
            .where(Proposal.action == action)
            .where(Proposal.payment_id == payment.payment_id)
        ).all()
        if action in MOVES_MONEY:
            amount = self.proposal.amount_paise
            repeated = any(p.amount_paise == amount for p in same) or bool(
                self.session.scalar(
                    select(func.count())
                    .where(Refund.payment_id == payment.payment_id)
                    .where(Refund.amount_paise == amount)
                    .where(Refund.status != "failed")
                )
            )
        else:
            # A payment can have two refunds to link. Different evidence means a
            # different refund.
            evidence = set(self.proposal.evidence_ids)
            repeated = any(set(p.evidence_ids) == evidence for p in same)
        if repeated:
            raise block(Rule.NOT_REPEATED, "This has already been done or approved")

    def totals(self, subject: Subject) -> None:
        amount = self.proposal.amount_paise
        midnight = self.at.astimezone(IST).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today = self.sum_of(
            money_in(COUNTED)
            .where(GuardDecision.decided_at >= midnight)
            .where(GuardDecision.decided_at < midnight + timedelta(days=1))
        )
        if today + amount > self.policy.daily_limit_paise:
            raise block(
                Rule.TOTALS,
                f"The money given back today would pass "
                f"{in_rupees(self.policy.daily_limit_paise)}",
            )
        since = self.at - timedelta(days=self.policy.customer_days)
        customer = self.sum_of(
            money_in(COUNTED)
            .outerjoin(Payment, Payment.id == Proposal.payment_id)
            .outerjoin(Dispute, Dispute.id == Proposal.dispute_id)
            .where(
                or_(
                    Payment.customer_id == subject.customer_id,
                    Dispute.customer_id == subject.customer_id,
                    Proposal.payment_id == subject.payment_id,
                )
            )
            .where(GuardDecision.decided_at > since)
        )
        if customer + amount > self.policy.customer_limit_paise:
            raise block(
                Rule.TOTALS,
                f"What this customer gets back in {self.policy.customer_days} days "
                f"would pass {in_rupees(self.policy.customer_limit_paise)}",
            )

    def amount(self, action: Action) -> None:
        amount = self.proposal.amount_paise
        if action in CHANGES_NOTHING:
            raise Stopped(Outcome.ALLOW, Rule.AMOUNT, "This changes nothing")
        too_much = action in GIVES_MONEY and amount > self.policy.hold_up_to_paise
        if action in DISPUTE_ANSWERS and not too_much:
            raise Stopped(
                Outcome.HOLD,
                Rule.DISPUTE_ANSWER,
                "Every answer to a bank needs a person",
            )
        shown = f"{in_rupees(amount)}"
        if amount <= self.policy.allow_up_to_paise:
            raise Stopped(Outcome.ALLOW, Rule.AMOUNT, f"{shown} needs no approval")
        # A change to the books moves no money, so a person can approve any size.
        if amount <= self.policy.hold_up_to_paise or action not in GIVES_MONEY:
            raise Stopped(Outcome.HOLD, Rule.AMOUNT, f"{shown} needs a person")
        raise block(Rule.AMOUNT, f"{shown} is too much to give back here")

    def sum_of(self, query: Select[int]) -> int:
        return int(self.session.scalar(query) or 0)


def money_in(states: Sequence[State]) -> Select[int]:
    """The money given back by proposals that have got to one of these states."""
    return (
        select(func.sum(Proposal.amount_paise))
        .join(GuardDecision, GuardDecision.proposal_id == Proposal.id)
        .join(ProposalState, ProposalState.proposal_id == Proposal.id)
        .where(ProposalState.state.in_(states))
        .where(Proposal.action.in_(GIVES_MONEY))
    )


def record(
    session: Session, proposal_id: UUID, decision: Decision, at: datetime
) -> None:
    session.add(as_record(proposal_id, decision, at))
    move(
        session,
        proposal_id,
        STATE_AFTER[decision.outcome],
        since=(State.PROPOSED,),
        actor="guard",
        detail=decision.reason,
        at=at,
    )


def as_record(proposal_id: UUID, decision: Decision, at: datetime) -> GuardDecision:
    return GuardDecision(
        proposal_id=proposal_id,
        outcome=decision.outcome,
        rule=decision.rule,
        reason=decision.reason,
        policy_version=decision.policy_version,
        decided_at=at,
    )


def as_decision(record: GuardDecision) -> Decision:
    return Decision(
        Outcome(record.outcome),
        Rule(record.rule),
        record.reason,
        record.policy_version,
    )


def set_switch(engine: Engine, *, stopped: bool, reason: str, by: str) -> None:
    """Stop or restart everything the guard controls. This needs no agent."""
    with Session(engine) as session, session.begin():
        changed = session.execute(
            update(GuardSwitch)
            .values(
                stopped=stopped, reason=reason, changed_by=by, changed_at=func.now()
            )
            .returning(GuardSwitch.id)
        ).all()
        if len(changed) != 1:
            raise RuntimeError("the kill switch is missing from the database")
