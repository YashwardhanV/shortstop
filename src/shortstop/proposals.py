"""Turns a finished investigation into the exact actions to put to the guard.

Code writes the proposals. The model's part ended with the causes and their evidence,
so it never chooses an amount or says where money goes.
"""

from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from shortstop.causes import Action
from shortstop.models import (
    InvestigationFinding,
    InvestigationRecord,
    MismatchCase,
    Payment,
    Proposal,
    Refund,
)
from shortstop.progress import add_proposal


def propose(session: Session, investigation_id: UUID) -> list[UUID]:
    """One proposal for each cause found, or one that sends the case to a person.

    Proposing again returns the same proposals. The caller commits.
    """
    run = session.get(InvestigationRecord, investigation_id)
    if run is None:
        raise LookupError(f"there is no investigation {investigation_id}")
    earlier = session.scalars(
        select(Proposal.id)
        .where(Proposal.investigation_id == investigation_id)
        .order_by(Proposal.position)
    ).all()
    if earlier:
        return list(earlier)

    case = session.get_one(MismatchCase, run.case_id)
    payment_id = case.transaction_id or case.ledger_transaction_id
    findings = session.scalars(
        select(InvestigationFinding)
        .where(InvestigationFinding.investigation_id == investigation_id)
        .order_by(InvestigationFinding.position)
    ).all()

    def proposal(position: int, action: str, amount: int, proof: list[str]) -> Proposal:
        refund = action == Action.REFUND_ONE_PAYMENT
        return Proposal(
            id=uuid4(),
            case_id=case.id,
            investigation_id=investigation_id,
            position=position,
            action=action,
            payment_id=payment_id,
            amount_paise=amount,
            destination=payment_id if refund else None,
            evidence_ids=proof,
        )

    proposals = [
        proposal(
            finding.position,
            finding.action,
            amount_for(session, finding, payment_id),
            finding.evidence_ids,
        )
        for finding in findings
    ] or [proposal(1, Action.SEND_TO_PERSON, 0, [])]
    for item in proposals:
        add_proposal(session, item)
    return [item.id for item in proposals]


def amount_for(
    session: Session, finding: InvestigationFinding, payment_id: str | None
) -> int:
    """How much the action is worth.

    For a double charge that is what the customer paid, less anything that has already
    gone back. The finding holds only what arrived, which is less again, because the
    gateway kept its fee.
    """
    if finding.action != Action.REFUND_ONE_PAYMENT:
        return abs(finding.amount_paise)
    returned = session.scalar(
        select(func.sum(Refund.amount_paise))
        .where(Refund.payment_id == payment_id)
        .where(Refund.status != "failed")
    )
    paid = session.get_one(Payment, payment_id).amount_paise
    return max(paid - int(returned or 0), 0)
