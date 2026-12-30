"""Lets a person approve one exact action, for thirty minutes."""

import hashlib
import json
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from shortstop.models import (
    Approval,
    GuardDecision,
    InvestigationRecord,
    LedgerEntry,
    MismatchCase,
    Payment,
    Proposal,
    SettlementLine,
)
from shortstop.money import paise_to_rupees
from shortstop.progress import State, WrongStateError, lock_state, move

LASTS = timedelta(minutes=30)
CODE_LENGTH = 8


class ApprovalError(Exception):
    pass


def fingerprint(proposal: Proposal) -> str:
    """A hash of everything about the action. Any change gives a different one."""
    exact = [
        str(proposal.id),
        proposal.case_id,
        proposal.action,
        proposal.payment_id,
        proposal.amount_paise,
        proposal.destination,
        proposal.evidence_ids,
    ]
    return hashlib.sha256(json.dumps(exact).encode()).hexdigest()


def code_for(proposal: Proposal) -> str:
    """What the reviewer types back, to show which action they were looking at."""
    return fingerprint(proposal)[:CODE_LENGTH]


def approve(
    engine: Engine, proposal_id: UUID, code: str, by: str, at: datetime
) -> None:
    with Session(engine) as session, session.begin():
        state = lock_state(session, proposal_id)
        if state.state != State.HELD:
            raise ApprovalError(f"this action is not waiting. It is {state.state}")
        proposal = session.get_one(Proposal, proposal_id)
        if code != code_for(proposal):
            raise ApprovalError("that code is not the one shown for this action")
        session.add(
            Approval(
                id=uuid4(),
                proposal_id=proposal_id,
                approved_by=by,
                fingerprint=fingerprint(proposal),
                approved_at=at,
                expires_at=at + LASTS,
            )
        )
        move(
            session,
            proposal_id,
            State.APPROVED,
            since=(State.HELD,),
            actor=by,
            detail=f"approved code {code}",
            at=at,
        )


def reject(
    engine: Engine, proposal_id: UUID, by: str, reason: str, at: datetime
) -> None:
    """Turn an action down. This works until the moment it is sent."""
    with Session(engine) as session, session.begin():
        try:
            move(
                session,
                proposal_id,
                State.REJECTED,
                since=(State.HELD, State.APPROVED, State.ALLOWED),
                actor=by,
                detail=reason,
                at=at,
            )
        except WrongStateError as error:
            raise ApprovalError(f"too late to reject: {error}") from error


def has_valid_approval(session: Session, proposal: Proposal, at: datetime) -> bool:
    approvals = session.scalars(
        select(Approval)
        .where(Approval.proposal_id == proposal.id)
        .where(Approval.approved_at <= at)
        .where(Approval.expires_at > at)
    )
    exact = fingerprint(proposal)
    return any(approval.fingerprint == exact for approval in approvals)


# --- What the reviewer sees ---------------------------------------------------------


def review(session: Session, proposal_id: UUID) -> str:
    proposal = session.get_one(Proposal, proposal_id)
    case = session.get_one(MismatchCase, proposal.case_id)
    decision = session.get(GuardDecision, proposal_id)
    run = (
        session.get(InvestigationRecord, proposal.investigation_id)
        if proposal.investigation_id
        else None
    )
    lines = [
        f"Proposal {proposal.id}",
        f"  Action:   {plain(proposal.action)}",
        f"  Amount:   ₹{paise_to_rupees(proposal.amount_paise)}",
        f"  Payment:  {plain(proposal.payment_id)}",
        f"  Goes to:  {plain(proposal.destination or 'no money moves')}",
        f"  Case:     {case.id}, {case.status}, "
        f"difference ₹{paise_to_rupees(case.difference_paise)}",
        f"  Reason:   {plain(case.reason)}",
        f"  Guard:    {plain(decision.reason) if decision else 'not checked yet'}",
        "  Evidence:",
        *(f"    - {evidence(session, ref)}" for ref in proposal.evidence_ids),
    ]
    if run is not None:
        lines.append(f"  The agent says: “{plain(run.explanation or 'nothing')}”")
    lines.append(f"  Code to approve exactly this: {code_for(proposal)}")
    return "\n".join(lines)


def evidence(session: Session, record_id: str) -> str:
    """The record itself, read from the database and not from the agent."""
    line = session.get(SettlementLine, record_id)
    if line is not None:
        return (
            f"{line.id}: settlement {plain(line.type)}, "
            f"₹{paise_to_rupees(line.credit)} in, ₹{paise_to_rupees(line.debit)} out"
        )
    entry = session.get(LedgerEntry, record_id)
    if entry is not None:
        return (
            f"{entry.id}: books, {plain(entry.entry_type)} "
            f"₹{paise_to_rupees(entry.amount_paise)} for {plain(entry.reference)}"
        )
    payment = session.get(Payment, record_id)
    if payment is not None:
        return (
            f"{payment.id}: payment of ₹{paise_to_rupees(payment.amount_paise)} "
            f"for {plain(payment.order_id)}, {payment.created_at:%d %b %Y %H:%M}"
        )
    return f"{plain(record_id)}: NOT FOUND"


def plain(text: str | None) -> str:
    """One line with nothing hidden, so outside text can't fake part of the review."""
    shown = " ".join(str(text).split())
    return "".join(c if c.isprintable() else "?" for c in shown)[:300]
