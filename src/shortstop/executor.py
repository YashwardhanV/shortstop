"""Sends refunds that are allowed or approved, and nothing else.

This is the only program that holds the Razorpay key. "Sending" is saved before the
request leaves. If anything goes wrong after that, the refund is looked up by its
receipt before it can be sent again.
"""

import argparse
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from shortstop.approvals import has_valid_approval
from shortstop.causes import Action
from shortstop.config import Settings
from shortstop.guard import MOVES_MONEY, Outcome
from shortstop.models import (
    GuardDecision,
    GuardSwitch,
    Proposal,
    ProposalState,
    Refund,
)
from shortstop.money import in_rupees
from shortstop.progress import State, WrongStateError, lock_state, log, move
from shortstop.razorpay import (
    ExecutorSettings,
    KeyRefusedError,
    Razorpay,
    RefundMade,
    RefusedError,
    UnclearError,
)

ACTOR = "executor"
READY = (State.ALLOWED, State.APPROVED)
# Longer than any request can take, so an older one can't still be on its way.
SETTLES_AFTER = timedelta(minutes=2)
MOST_ATTEMPTS = 3


class NotReady(Exception):  # noqa: N818  Often this is no error, just not yet.
    """This proposal may not be sent now."""


@dataclass(frozen=True)
class Job:
    """What to send. Copied out, so that no database lock is held while we wait."""

    proposal_id: UUID
    payment_id: str
    amount_paise: int
    attempt: int
    ready_state: State

    @property
    def receipt(self) -> str:
        return self.proposal_id.hex


def send(engine: Engine, razorpay: Razorpay, proposal_id: UUID, at: datetime) -> State:
    """Send one refund. Raises NotReady if it may not be sent."""
    job = claim(engine, proposal_id, at)
    try:
        made = razorpay.refund(job.payment_id, job.amount_paise, job.receipt)
    except KeyRefusedError:
        # Razorpay did nothing, so put the refund back as it was and stop.
        settle(engine, job, job.ready_state, "Razorpay refused the key", at)
        raise
    except RefusedError as error:
        # On a later attempt the first one may still be on its way.
        first = job.attempt == 1
        return settle(
            engine, job, State.FAILED if first else State.UNCLEAR, str(error), at
        )
    except UnclearError as error:
        return settle(engine, job, State.UNCLEAR, str(error), at)
    return finish(engine, job, made, at)


def claim(
    engine: Engine,
    proposal_id: UUID,
    at: datetime,
    actions: Collection[Action] = MOVES_MONEY,
) -> Job:
    """Check everything once more and save that we are about to send."""
    with Session(engine) as session, session.begin():
        # The guard locks this row too, so the kill switch can't change under us.
        switch = session.scalars(select(GuardSwitch).with_for_update()).one()
        row = lock_state(session, proposal_id)
        ready_state = State(row.state)
        if ready_state not in READY:
            raise NotReady(f"the proposal is {ready_state}")
        proposal = session.get_one(Proposal, proposal_id)
        if proposal.action not in actions or proposal.payment_id is None:
            raise NotReady(f"{proposal.action} is not for this program")
        if switch.stopped:
            raise NotReady(f"the kill switch is on: {switch.reason}")
        decision = session.get_one(GuardDecision, proposal_id)
        expired = ready_state == State.APPROVED and not has_valid_approval(
            session, proposal, at
        )
        if expired:
            move(
                session,
                proposal_id,
                State.HELD,
                since=(State.APPROVED,),
                actor=ACTOR,
                detail="the approval ran out or was for something else",
                at=at,
            )
        elif ready_state == State.ALLOWED and decision.outcome != Outcome.ALLOW:
            raise NotReady("the guard did not allow this")
        else:
            row.attempts += 1
            row.sent_at = at
            move(
                session,
                proposal_id,
                State.SENDING,
                since=READY,
                actor=ACTOR,
                detail=f"attempt {row.attempts}",
                at=at,
            )
            job = job_for(proposal, row, ready_state)
    if expired:
        raise NotReady("the approval has expired")
    return job


def job_for(proposal: Proposal, row: ProposalState, ready_state: State) -> Job:
    assert proposal.payment_id is not None
    return Job(
        proposal_id=proposal.id,
        payment_id=proposal.payment_id,
        amount_paise=proposal.amount_paise,
        attempt=row.attempts,
        ready_state=ready_state,
    )


def settle(engine: Engine, job: Job, to: State, detail: str, at: datetime) -> State:
    """Record an ending without a refund, unless the refund was found meanwhile."""
    with Session(engine) as session, session.begin():
        try:
            move(
                session,
                job.proposal_id,
                to,
                since=(State.SENDING, State.UNCLEAR),
                actor=ACTOR,
                detail=detail,
                at=at,
            )
        except WrongStateError as error:
            return error.state
    return to


def finish(engine: Engine, job: Job, made: RefundMade, at: datetime) -> State:
    """Record what Razorpay did. A refund that failed there gives back its limits."""
    if made.status == "failed":
        return settle(engine, job, State.FAILED, f"{made.id} failed at Razorpay", at)
    with Session(engine) as session, session.begin():
        row = lock_state(session, job.proposal_id)
        if row.state == State.DONE:
            return State.DONE
        row.state = State.DONE
        row.refund_id = made.id
        session.add(
            Refund(
                id=made.id,
                payment_id=job.payment_id,
                amount_paise=job.amount_paise,
                status=made.status,
                created_at=at,
            )
        )
        log(session, job.proposal_id, State.DONE, ACTOR, f"refund {made.id}", at)
    return State.DONE


# --- After something went wrong -----------------------------------------------------


def recover(engine: Engine, razorpay: Razorpay, at: datetime) -> None:
    """Find out what became of every refund whose end we never saw."""
    with Session(engine) as session:
        rows = session.execute(
            select(Proposal, ProposalState, GuardDecision)
            .join(ProposalState, ProposalState.proposal_id == Proposal.id)
            .join(GuardDecision, GuardDecision.proposal_id == Proposal.id)
            .where(ProposalState.state.in_([State.SENDING, State.UNCLEAR]))
            .where(Proposal.action.in_(MOVES_MONEY))
            .order_by(ProposalState.sent_at)
        ).all()
        lost = []
        for proposal, row, decision in rows:
            allowed = decision.outcome == Outcome.ALLOW
            ready_state = State.ALLOWED if allowed else State.APPROVED
            lost.append((job_for(proposal, row, ready_state), row.sent_at))

    for job, sent_at in lost:
        assert sent_at is not None  # Set when it was claimed.
        try:
            made = razorpay.find_refund(job.payment_id, job.amount_paise, job.receipt)
        except (UnclearError, RefusedError):
            continue
        if made is not None:
            finish(engine, job, made, at)
        # A recent one may still be on its way, so not finding it proves nothing.
        elif at - sent_at >= SETTLES_AFTER and job.attempt < MOST_ATTEMPTS:
            settle(engine, job, job.ready_state, "Razorpay has no such refund", at)


def run_once(
    engine: Engine,
    razorpay: Razorpay,
    at: datetime,
    tell: Callable[[str], None] = lambda _: None,
) -> None:
    """Clear up first, then send everything that is ready."""
    recover(engine, razorpay, at)
    with Session(engine) as session:
        ready = session.execute(
            select(Proposal.id, Proposal.payment_id, Proposal.amount_paise)
            .join(ProposalState, ProposalState.proposal_id == Proposal.id)
            .where(ProposalState.state.in_(READY))
            .where(Proposal.action.in_(MOVES_MONEY))
            .order_by(Proposal.created_at)
        ).all()
    for proposal_id, payment_id, amount in ready:
        try:
            result: str = send(engine, razorpay, proposal_id, at)
        except NotReady as error:
            result = f"not sent, {error}"
        tell(f"{in_rupees(amount)} for {payment_id}: {result}")


def main() -> None:
    argparse.ArgumentParser(
        description="Clear up unfinished refunds, then send those that are ready."
    ).parse_args()
    razorpay = Razorpay(ExecutorSettings())  # type: ignore[call-arg]
    engine = create_engine(Settings().database_url)
    try:
        run_once(engine, razorpay, datetime.now(UTC), tell=print)
    finally:
        engine.dispose()
