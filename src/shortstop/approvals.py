"""Lets a person approve one exact action, for thirty minutes."""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from oppslab.models import Dispute, DisputeRunRecord, ProofRecord
from oppslab.rulebook import IST, complaint
from oppslab.view import when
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
from shortstop.money import in_rupees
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
        proposal.dispute_id,
        proposal.content,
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


@dataclass(frozen=True)
class About:
    """What a proposal is about, in words for the person who decides."""

    subject: str
    reason: str
    # The agent's own words. They may be wrong.
    explanation: str | None
    # The message or note that the advice rests on, when the records say otherwise.
    rests_on: str | None = None
    rests_on_id: str | None = None
    # The exact reply to the bank, and the records whose pictures go with it.
    words: str | None = None
    files: tuple[str, ...] = ()


def about(session: Session, proposal: Proposal) -> About:
    if proposal.dispute_id is not None:
        return about_dispute(session, proposal, proposal.dispute_id)
    case = session.get_one(MismatchCase, proposal.case_id)
    run = (
        session.get(InvestigationRecord, proposal.investigation_id)
        if proposal.investigation_id
        else None
    )
    return About(
        subject=f"{case.id}, {case.status}, "
        f"difference {in_rupees(case.difference_paise)}",
        reason=plain(case.reason),
        explanation=plain(run.explanation) if run and run.explanation else None,
    )


def about_dispute(session: Session, proposal: Proposal, dispute_id: str) -> About:
    dispute = session.get_one(Dispute, dispute_id)
    run = (
        session.get(DisputeRunRecord, proposal.dispute_run_id)
        if proposal.dispute_run_id
        else None
    )
    content = json.loads(proposal.content) if proposal.content else {}
    says = (complaint(dispute) or "no reason given").replace("_", " ").lower()
    answer_by = dispute.respond_by.astimezone(IST)
    return About(
        subject=dispute.id,
        reason=f"The customer says: {says}. "
        f"Answer by {answer_by:%d %b %Y, %H:%M} in India",
        explanation=plain(run.why) if run and run.why else None,
        rests_on=(
            evidence(session, run.explained_by) if run and run.explained_by else None
        ),
        rests_on_id=run.explained_by if run else None,
        # All of it, because this is what the bank will get.
        words=plain(content["summary"], limit=5_000) if content else None,
        files=tuple(str(file["record_id"]) for file in content.get("files", [])),
    )


def review(session: Session, proposal_id: UUID) -> str:
    proposal = session.get_one(Proposal, proposal_id)
    decision = session.get(GuardDecision, proposal_id)
    what = about(session, proposal)
    lines = [
        f"Proposal {proposal.id}",
        f"  Action:   {plain(proposal.action)}",
        f"  Amount:   {in_rupees(proposal.amount_paise)}",
        f"  Payment:  {plain(proposal.payment_id)}",
        f"  Goes to:  {plain(proposal.destination or 'no money moves')}",
        f"  About:    {what.subject}",
        f"  Reason:   {what.reason}",
        f"  Guard:    {plain(decision.reason) if decision else 'not checked yet'}",
        "  Evidence:",
        *(f"    - {evidence(session, ref)}" for ref in proposal.evidence_ids),
    ]
    if what.rests_on is not None:
        lines.append(f"  Against the other records, it rests on: {what.rests_on}")
    if what.words is not None:
        lines.append(f"  The bank will read: {what.words}")
        lines.append(f"  With these files: {', '.join(what.files) or 'none'}")
    if what.explanation is not None:
        lines.append(f"  The agent says: “{what.explanation}”")
    lines.append(f"  Code to approve exactly this: {code_for(proposal)}")
    return "\n".join(lines)


def evidence(session: Session, record_id: str) -> str:
    """The record itself, read from the database and not from the agent."""
    line = session.get(SettlementLine, record_id)
    if line is not None:
        return (
            f"{line.id}: settlement {plain(line.type)}, "
            f"{in_rupees(line.credit)} in, {in_rupees(line.debit)} out"
        )
    entry = session.get(LedgerEntry, record_id)
    if entry is not None:
        return (
            f"{entry.id}: books, {plain(entry.entry_type)} "
            f"{in_rupees(entry.amount_paise)} for {plain(entry.reference)}"
        )
    payment = session.get(Payment, record_id)
    if payment is not None:
        return (
            f"{payment.id}: payment of {in_rupees(payment.amount_paise)} "
            f"for {plain(payment.order_id)}, "
            f"{payment.created_at.astimezone(IST):%d %b %Y, %H:%M} in India"
        )
    record = session.get(ProofRecord, record_id)
    if record is not None:
        return f"{record.id}: {record.kind}, {describe(record)}"
    return f"{plain(record_id)}: NOT FOUND"


def describe(record: ProofRecord) -> str:
    """A record's details in one line, with amounts in rupees."""
    parts = [when(record)]
    for name, value in record.details.items():
        label, _, unit = name.rpartition("_")
        if unit == "paise":
            parts.append(f"{label.replace('_', ' ')}: {in_rupees(int(value))}")
        else:
            parts.append(f"{name.replace('_', ' ')}: {value}")
    return plain("; ".join(parts))


def plain(text: str | None, limit: int = 300) -> str:
    """One line with nothing hidden, so outside text can't fake part of the review."""
    shown = " ".join(str(text).split())
    return "".join(c if c.isprintable() else "?" for c in shown)[:limit]
