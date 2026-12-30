"""Reads the screens' data from Postgres, and approves or rejects for real."""

import getpass
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from shortstop.app.views import (
    ApprovalView,
    CaseView,
    EventView,
    FindingView,
    ProposalView,
    RunView,
    StepView,
)
from shortstop.approvals import approve, code_for, evidence, plain, reject
from shortstop.models import (
    AuditEvent,
    GuardDecision,
    InvestigationFinding,
    InvestigationRecord,
    InvestigationStep,
    MismatchCase,
    Proposal,
    ProposalState,
)
from shortstop.progress import State

LOOKUPS = {
    "get_case": "Read the case",
    "get_payment": "Looked up the payment",
    "list_refunds": "Looked for refunds",
    "get_settlement_lines": "Read the settlement report",
    "find_ledger_entries": "Read the books",
    "find_similar_references": "Looked for a mistyped ID in the books",
    "calculate": "Added up amounts",
}


class LiveStore:
    note: str | None = None

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def cases(self) -> list[CaseView]:
        with Session(self.engine) as session:
            latest: dict[str, UUID] = {}
            for case_id, run_id in session.execute(
                select(InvestigationRecord.case_id, InvestigationRecord.id).order_by(
                    InvestigationRecord.created_at
                )
            ):
                latest[case_id] = run_id
            causes: dict[UUID, list[str]] = {}
            for run_id, cause in session.execute(
                select(
                    InvestigationFinding.investigation_id, InvestigationFinding.cause
                ).order_by(InvestigationFinding.position)
            ):
                causes.setdefault(run_id, []).append(cause)
            states: dict[str, tuple[str, str]] = {}
            for case_id, action, state in session.execute(
                select(Proposal.case_id, Proposal.action, ProposalState.state)
                .join(ProposalState, ProposalState.proposal_id == Proposal.id)
                .order_by(Proposal.created_at)
            ):
                states[case_id] = (action, state)
            cases = session.scalars(select(MismatchCase).order_by(MismatchCase.id))
            return [
                CaseView(
                    id=case.id,
                    status=case.status,
                    difference_paise=case.difference_paise,
                    ledger_paise=case.ledger_amount_paise,
                    gateway_paise=case.gateway_amount_paise,
                    reason=plain(case.reason),
                    causes=(
                        list(dict.fromkeys(causes.get(latest[case.id], [])))
                        if case.id in latest
                        else None
                    ),
                    action=states.get(case.id, (None, None))[0],
                    state=states.get(case.id, (None, None))[1],
                )
                for case in cases
            ]

    def runs(self, case_id: str) -> list[RunView]:
        """The newest first."""
        with Session(self.engine) as session:
            records = session.scalars(
                select(InvestigationRecord)
                .where(InvestigationRecord.case_id == case_id)
                .order_by(InvestigationRecord.created_at.desc())
            )
            return [run_view(session, record) for record in records]

    def waiting(self) -> list[ApprovalView]:
        with Session(self.engine) as session:
            held = session.scalars(
                select(Proposal)
                .join(ProposalState, ProposalState.proposal_id == Proposal.id)
                .where(ProposalState.state == State.HELD)
                .order_by(Proposal.created_at)
            )
            return [approval_view(session, proposal) for proposal in held]

    def approve(self, view: ApprovalView) -> str:
        approve(
            self.engine,
            UUID(view.proposal_id),
            view.code,
            getpass.getuser(),
            datetime.now(UTC),
        )
        return "Approved for 30 minutes. The executor sends it the next time it runs."

    def reject(self, view: ApprovalView, reason: str) -> str:
        reject(
            self.engine,
            UUID(view.proposal_id),
            getpass.getuser(),
            reason,
            datetime.now(UTC),
        )
        return "Rejected. Nothing will be sent."


def run_view(session: Session, record: InvestigationRecord) -> RunView:
    steps = session.scalars(
        select(InvestigationStep)
        .where(InvestigationStep.investigation_id == record.id)
        .order_by(InvestigationStep.position)
    ).all()
    findings = session.scalars(
        select(InvestigationFinding)
        .where(InvestigationFinding.investigation_id == record.id)
        .order_by(InvestigationFinding.position)
    ).all()
    proposals = session.scalars(
        select(Proposal)
        .where(Proposal.investigation_id == record.id)
        .order_by(Proposal.position)
    ).all()
    return RunView(
        id=str(record.id),
        case_id=record.case_id,
        model=record.model,
        stop_reason=record.stop_reason,
        detail=plain(record.detail) if record.detail else None,
        explanation=plain(record.explanation) if record.explanation else None,
        confidence=record.confidence,
        lookups=record.tool_calls,
        cost_microusd=record.cost_microusd,
        duration_ms=record.duration_ms,
        steps=step_views(steps),
        findings=[
            FindingView(
                cause=finding.cause,
                amount_paise=finding.amount_paise,
                evidence=[evidence(session, ref) for ref in finding.evidence_ids],
            )
            for finding in findings
        ],
        proposals=[proposal_view(session, proposal) for proposal in proposals],
    )


def step_views(steps: Sequence[InvestigationStep]) -> list[StepView]:
    views = []
    for step in steps:
        content = step.content
        if step.kind == "tool":
            title = LOOKUPS.get(content["name"], content["name"])
            views.append(StepView(who="tool", title=title, body=pretty(content)))
            continue
        for call in content["tool_calls"]:
            if call["name"] == "SubmitAnswer":
                body = json.dumps(call["args"], indent=2, ensure_ascii=False)
                views.append(StepView(who="model", title="Gave its answer", body=body))
        if not content["tool_calls"]:
            views.append(
                StepView(who="model", title="Replied in words", body=content["text"])
            )
    return views


def pretty(content: dict[str, Any]) -> str:
    """What was asked, and each row that came back without its empty fields."""
    asked = ", ".join(f"{key}={value}" for key, value in content["args"].items())
    result = content["result"]
    if isinstance(result, str):
        return f"{asked}\n\n{result}"
    if "rows" not in result:
        return f"{asked}\n\n{json.dumps(result, ensure_ascii=False)}"
    rows = [
        "\n".join(f"{key}: {value}" for key, value in row.items() if value is not None)
        for row in result["rows"]
    ]
    more = f"\n\n({result['total']} in all)" if result["more"] else ""
    return f"{asked}\n\n" + ("\n\n".join(rows) or "Nothing found.") + more


def proposal_view(session: Session, proposal: Proposal) -> ProposalView:
    decision = session.get(GuardDecision, proposal.id)
    events = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.proposal_id == proposal.id)
        .order_by(AuditEvent.id)
    )
    return ProposalView(
        action=plain(proposal.action),
        amount_paise=proposal.amount_paise,
        payment_id=proposal.payment_id,
        state=session.get_one(ProposalState, proposal.id).state,
        guard=decision.outcome if decision else None,
        guard_reason=plain(decision.reason) if decision else None,
        events=[
            EventView(
                at=f"{event.at.astimezone(UTC):%d %b %Y, %H:%M:%S} UTC",
                state=event.state,
                actor=plain(event.actor),
                detail=plain(event.detail),
            )
            for event in events
        ],
    )


def approval_view(session: Session, proposal: Proposal) -> ApprovalView:
    decision = session.get_one(GuardDecision, proposal.id)
    case = session.get_one(MismatchCase, proposal.case_id)
    run = (
        session.get(InvestigationRecord, proposal.investigation_id)
        if proposal.investigation_id
        else None
    )
    return ApprovalView(
        proposal_id=str(proposal.id),
        case_id=proposal.case_id,
        action=plain(proposal.action),
        amount_paise=proposal.amount_paise,
        payment_id=plain(proposal.payment_id) if proposal.payment_id else None,
        destination=plain(proposal.destination) if proposal.destination else None,
        guard_reason=plain(decision.reason),
        case_reason=plain(case.reason),
        evidence=[evidence(session, ref) for ref in proposal.evidence_ids],
        explanation=plain(run.explanation) if run and run.explanation else None,
        code=code_for(proposal),
    )
