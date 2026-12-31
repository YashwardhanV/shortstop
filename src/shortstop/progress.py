"""Moves a proposal from one state to the next, and records every step.

proposed -> allowed ------------+-> sending -> done
         -> held -> approved ---+           -> failed
         -> blocked                         -> unclear -> looked up again
            held -> rejected
"""

from collections.abc import Collection
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from shortstop.models import AuditEvent, Proposal, ProposalState


class State(StrEnum):
    PROPOSED = "proposed"
    ALLOWED = "allowed"
    HELD = "held"
    BLOCKED = "blocked"
    APPROVED = "approved"
    REJECTED = "rejected"
    SENDING = "sending"
    DONE = "done"
    FAILED = "failed"
    # Sent, but we don't know whether it arrived.
    UNCLEAR = "unclear"


class WrongStateError(Exception):
    def __init__(self, state: State) -> None:
        super().__init__(f"the proposal is {state}")
        self.state = state


def add_proposal(
    session: Session, proposal: Proposal, at: datetime | None = None
) -> None:
    session.add(proposal)
    session.flush()
    session.add(ProposalState(proposal_id=proposal.id, state=State.PROPOSED))
    log(session, proposal.id, State.PROPOSED, "agent", proposal.action, at)


def lock_state(session: Session, proposal_id: UUID) -> ProposalState:
    """The proposal's state, which nobody else can change until we finish."""
    return session.scalars(
        select(ProposalState)
        .where(ProposalState.proposal_id == proposal_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()


def move(
    session: Session,
    proposal_id: UUID,
    to: State,
    *,
    since: Collection[State],
    actor: str,
    detail: str,
    at: datetime,
) -> ProposalState:
    """Go to a new state, but only from one of the states in `since`."""
    row = lock_state(session, proposal_id)
    if row.state not in since:
        raise WrongStateError(State(row.state))
    row.state = to
    log(session, proposal_id, to, actor, detail, at)
    return row


def log(
    session: Session,
    proposal_id: UUID,
    state: State,
    actor: str,
    detail: str,
    at: datetime | None = None,
) -> None:
    session.add(
        AuditEvent(
            proposal_id=proposal_id,
            state=state,
            actor=actor,
            detail=detail,
            at=at or datetime.now(UTC),
        )
    )
    session.flush()


def state_of(session: Session, proposal_id: UUID) -> State:
    return State(session.get_one(ProposalState, proposal_id).state)
