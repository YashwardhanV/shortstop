"""Turns the agent's advice into one exact answer, for the guard and for a person."""

import hashlib
import json
import re
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from oppslab.files import draw
from oppslab.models import Dispute, DisputeRunRecord, ProofFile, ProofRecord
from oppslab.rulebook import Choice
from shortstop.causes import Action
from shortstop.models import Proposal
from shortstop.progress import add_proposal

# Where Razorpay wants each kind of record. `others` needs a name for each kind.
FIELDS = {
    "order": "billing_proof",
    "payment": "billing_proof",
    "delivery": "shipping_proof",
    "chat": "customer_communication",
    "policy": "refund_cancellation_policy",
    "refund": "refund_confirmation",
    "bank": "refund_confirmation",
    "authorisation": "access_activity_log",
    "invoice": "billing_proof",
    "customer": "others",
}


def propose_answer(
    session: Session, run_id: UUID, at: datetime | None = None
) -> UUID | None:
    """The proposal for a finished run, or None if a person has to look first.

    Proposing again returns the same proposal. The caller commits.
    """
    run = session.get(DisputeRunRecord, run_id)
    if run is None:
        raise LookupError(f"there is no dispute run {run_id}")
    earlier = session.scalar(
        select(Proposal.id).where(Proposal.dispute_run_id == run_id)
    )
    if earlier is not None:
        return earlier
    fight = run.choice == Choice.FIGHT and run.reply is not None
    if not fight and run.choice != Choice.ACCEPT:
        return None

    dispute = session.get_one(Dispute, run.dispute_id)
    cited = cited_in(run.reply or "") if fight else run.evidence_ids
    proposal = Proposal(
        id=uuid4(),
        case_id=None,
        dispute_id=dispute.id,
        dispute_run_id=run_id,
        investigation_id=None,
        position=None,
        action=Action.SUBMIT_REPLY if fight else Action.ACCEPT_DISPUTE,
        payment_id=dispute.payment_id,
        amount_paise=dispute.amount_paise,
        destination=None if fight else dispute.payment_id,
        evidence_ids=cited,
        content=exact_reply(session, run.reply or "", cited) if fight else None,
    )
    add_proposal(session, proposal, at)
    return proposal.id


def cited_in(reply: str) -> list[str]:
    """The records a reply cites, each once, in the order they come up."""
    found = [
        evidence_id.strip()
        for group in re.findall(r"\[([^\]]+)\]", reply)
        for evidence_id in group.split(",")
    ]
    return list(dict.fromkeys(found))


def exact_reply(session: Session, reply: str, cited: list[str]) -> str:
    """The words, and the hash of every picture that goes with them."""
    files = []
    for record_id in cited:
        record = session.get_one(ProofRecord, record_id)
        image = draw(record)
        sha256 = hashlib.sha256(image).hexdigest()
        session.execute(
            insert(ProofFile)
            .values(sha256=sha256, record_id=record_id, image=image)
            .on_conflict_do_nothing()
        )
        files.append(
            {
                "record_id": record_id,
                "kind": record.kind,
                "field": FIELDS[record.kind],
                "sha256": sha256,
            }
        )
    return json.dumps({"summary": reply, "files": files}, sort_keys=True)
