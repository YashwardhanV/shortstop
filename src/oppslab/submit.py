"""Takes answers to Razorpay. Like Shortstop's executor, it alone holds the key.

A reply is saved there as a draft first, which commits to nothing. It is only submitted,
and a dispute is only accepted, after a person has approved exactly that. If the answer
gets lost on the way, Razorpay is asked what became of the dispute before anything is
sent again.
"""

import argparse
import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from oppslab.models import Dispute, Draft, ProofFile
from shortstop.causes import Action
from shortstop.config import Settings
from shortstop.executor import (
    ACTOR,
    MOST_ATTEMPTS,
    READY,
    SETTLES_AFTER,
    Job,
    NotReady,
    claim,
    job_for,
    settle,
)
from shortstop.guard import DISPUTE_ANSWERS, Outcome
from shortstop.models import GuardDecision, GuardSwitch, Proposal, ProposalState
from shortstop.progress import State, lock_state, log
from shortstop.razorpay import (
    ExecutorSettings,
    KeyRefusedError,
    Razorpay,
    RefusedError,
    UnclearError,
)

# What a dispute looks like at Razorpay once our answer has got through.
ANSWERED = {Action.SUBMIT_REPLY: "under_review", Action.ACCEPT_DISPUTE: "lost"}


def run_once(
    engine: Engine,
    razorpay: Razorpay,
    at: datetime,
    tell: Callable[[str], None] = lambda _: None,
) -> None:
    """Clear up first, then save drafts, then send what a person has approved."""
    recover(engine, razorpay, at)
    for proposal_id, dispute_id in waiting(engine, (State.HELD, *READY), at):
        said = save_draft(engine, razorpay, proposal_id, at)
        if said is not None:
            tell(f"{dispute_id}: {said}")
    for proposal_id, dispute_id in waiting(engine, READY, at):
        try:
            result: str = send(engine, razorpay, proposal_id, at)
        except NotReady as error:
            result = f"not sent, {error}"
        tell(f"{dispute_id}: {result}")


def waiting(
    engine: Engine, states: tuple[State, ...], at: datetime
) -> list[tuple[UUID, str]]:
    """Answers in these states whose deadline hasn't passed."""
    with Session(engine) as session:
        rows = session.execute(
            select(Proposal.id, Dispute.id)
            .join(ProposalState, ProposalState.proposal_id == Proposal.id)
            .join(Dispute, Dispute.id == Proposal.dispute_id)
            .where(ProposalState.state.in_(states))
            .where(Proposal.action.in_(DISPUTE_ANSWERS))
            .where(Dispute.respond_by > at)
            .order_by(Dispute.respond_by)
        )
        return [(proposal_id, dispute_id) for proposal_id, dispute_id in rows]


# --- The draft ----------------------------------------------------------------------


def save_draft(
    engine: Engine, razorpay: Razorpay, proposal_id: UUID, at: datetime
) -> str | None:
    """Upload the files and save the reply, without sending it to the bank.

    Returns what happened, or None if there was nothing to do.
    """
    with Session(engine) as session:
        proposal = session.get_one(Proposal, proposal_id)
        draft = session.get(Draft, proposal_id)
        stopped = session.scalars(select(GuardSwitch)).one().stopped
        if stopped or proposal.action != Action.SUBMIT_REPLY or not proposal.content:
            return None
        if draft is not None and draft.saved_at is not None:
            return None
        content = json.loads(proposal.content)
        documents: dict[str, str] = dict(draft.documents) if draft else {}

    try:
        for file in content["files"]:
            if file["sha256"] in documents:
                continue
            image = exact_file(engine, file["sha256"])
            documents[file["sha256"]] = razorpay.upload(
                f"{file['record_id']}.png", image
            )
            remember(engine, proposal_id, documents, None)
        razorpay.contest_dispute(
            proposal.dispute_id or "",
            proposal.amount_paise,
            content["summary"],
            in_fields(content["files"], documents),
            submit=False,
        )
    except (UnclearError, RefusedError) as error:
        # A draft commits to nothing, so the next run simply tries again.
        return f"no draft yet, {error}"
    remember(engine, proposal_id, documents, at)
    with Session(engine) as session, session.begin():
        state = State(lock_state(session, proposal_id).state)
        log(session, proposal_id, state, ACTOR, "saved as a draft at Razorpay", at)
    return "saved as a draft, and not sent"


def exact_file(engine: Engine, sha256: str) -> bytes:
    with Session(engine) as session:
        image = session.get_one(ProofFile, sha256).image
    if hashlib.sha256(image).hexdigest() != sha256:
        raise ValueError(f"{sha256[:8]} is not the file that was proposed")
    return image


def remember(
    engine: Engine, proposal_id: UUID, documents: dict[str, str], at: datetime | None
) -> None:
    with Session(engine) as session, session.begin():
        session.merge(
            Draft(proposal_id=proposal_id, documents=dict(documents), saved_at=at)
        )


def in_fields(
    files: list[dict[str, str]], documents: dict[str, str]
) -> dict[str, object]:
    """Razorpay's document IDs, sorted into the fields that it has for them."""
    fields: dict[str, Any] = {}
    for file in files:
        document = documents[file["sha256"]]
        if file["field"] == "others":
            fields.setdefault("others", []).append(
                {"type": file["kind"], "document_ids": [document]}
            )
        else:
            fields.setdefault(file["field"], []).append(document)
    return fields


# --- The answer ---------------------------------------------------------------------


def send(engine: Engine, razorpay: Razorpay, proposal_id: UUID, at: datetime) -> State:
    with Session(engine) as session:
        proposal = session.get_one(Proposal, proposal_id)
        draft = session.get(Draft, proposal_id)
    action = Action(proposal.action)
    if action == Action.SUBMIT_REPLY and (draft is None or draft.saved_at is None):
        raise NotReady("its draft isn't saved yet")
    # This checks the approval against the exact words and files, and saves that we are
    # about to send.
    job = claim(engine, proposal_id, at, actions=DISPUTE_ANSWERS)
    dispute_id = proposal.dispute_id or ""
    try:
        if action == Action.SUBMIT_REPLY:
            assert draft is not None and proposal.content is not None
            content = json.loads(proposal.content)
            status = razorpay.contest_dispute(
                dispute_id,
                job.amount_paise,
                content["summary"],
                in_fields(content["files"], draft.documents),
                submit=True,
            )
        else:
            status = razorpay.accept_dispute(dispute_id)
    except KeyRefusedError:
        settle(engine, job, job.ready_state, "Razorpay refused the key", at)
        raise
    except RefusedError as error:
        # On a later attempt the first one may have got through.
        first = job.attempt == 1
        return settle(
            engine, job, State.FAILED if first else State.UNCLEAR, str(error), at
        )
    except UnclearError as error:
        return settle(engine, job, State.UNCLEAR, str(error), at)
    if status != ANSWERED[action]:
        return settle(engine, job, State.UNCLEAR, f"the dispute is {status}", at)
    return finish(engine, job, dispute_id, status, at)


def finish(
    engine: Engine, job: Job, dispute_id: str, status: str, at: datetime
) -> State:
    with Session(engine) as session, session.begin():
        row = lock_state(session, job.proposal_id)
        if row.state != State.DONE:
            row.state = State.DONE
            dispute = session.get_one(Dispute, dispute_id)
            dispute.status = status
            if status == ANSWERED[Action.ACCEPT_DISPUTE]:
                dispute.amount_deducted_paise = job.amount_paise
            detail = f"the dispute is {status.replace('_', ' ')}"
            log(session, job.proposal_id, State.DONE, ACTOR, detail, at)
    return State.DONE


def recover(engine: Engine, razorpay: Razorpay, at: datetime) -> None:
    """Ask Razorpay what became of every answer whose end we never saw."""
    with Session(engine) as session:
        rows = session.execute(
            select(Proposal, ProposalState, GuardDecision)
            .join(ProposalState, ProposalState.proposal_id == Proposal.id)
            .join(GuardDecision, GuardDecision.proposal_id == Proposal.id)
            .where(ProposalState.state.in_([State.SENDING, State.UNCLEAR]))
            .where(Proposal.action.in_(DISPUTE_ANSWERS))
        ).all()
        lost = []
        for proposal, row, decision in rows:
            allowed = decision.outcome == Outcome.ALLOW
            job = job_for(proposal, row, State.ALLOWED if allowed else State.APPROVED)
            lost.append((job, proposal.dispute_id or "", proposal.action, row.sent_at))

    for job, dispute_id, action, sent_at in lost:
        assert sent_at is not None  # Set when it was claimed.
        try:
            status = razorpay.dispute_status(dispute_id)
        except (UnclearError, RefusedError):
            continue
        if status == ANSWERED[Action(action)]:
            finish(engine, job, dispute_id, status, at)
        elif status != "open":
            detail = f"Razorpay says that the dispute is {status}"
            settle(engine, job, State.FAILED, detail, at)
        # A recent one may still be on its way, so “open” proves nothing yet.
        elif at - sent_at >= SETTLES_AFTER and job.attempt < MOST_ATTEMPTS:
            settle(engine, job, job.ready_state, "the dispute is still open", at)


def main() -> None:
    argparse.ArgumentParser(
        description="Save drafts of replies, and send the answers that are approved."
    ).parse_args()
    razorpay = Razorpay(ExecutorSettings())  # type: ignore[call-arg]
    engine = create_engine(Settings().database_url)
    try:
        run_once(engine, razorpay, datetime.now(UTC), tell=print)
    finally:
        engine.dispose()
