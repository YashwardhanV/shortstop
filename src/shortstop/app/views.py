"""What the screens show, as plain data. It comes from Postgres or from a recording."""

from typing import Protocol

from pydantic import BaseModel, ConfigDict

from shortstop.money import in_rupees


class View(BaseModel):
    model_config = ConfigDict(frozen=True)


class CaseView(View):
    id: str
    status: str
    difference_paise: int
    ledger_paise: int | None
    gateway_paise: int | None
    reason: str
    # None until the agent has looked at it. Empty means it said UNKNOWN.
    causes: list[str] | None
    # Its latest proposal, and where that has got to.
    action: str | None
    state: str | None


class StepView(View):
    who: str
    title: str
    body: str


class FindingView(View):
    cause: str
    amount_paise: int
    evidence: list[str]


class EventView(View):
    at: str
    state: str
    actor: str
    detail: str


class ProposalView(View):
    action: str
    amount_paise: int
    payment_id: str | None
    state: str
    guard: str | None
    guard_reason: str | None
    events: list[EventView]


class RunView(View):
    id: str
    case_id: str
    model: str
    stop_reason: str
    detail: str | None
    explanation: str | None
    confidence: str | None
    lookups: int
    cost_microusd: int
    duration_ms: int
    steps: list[StepView]
    findings: list[FindingView]
    proposals: list[ProposalView]


class ApprovalView(View):
    proposal_id: str
    case_id: str
    action: str
    amount_paise: int
    payment_id: str | None
    destination: str | None
    guard_reason: str
    case_reason: str
    evidence: list[str]
    explanation: str | None
    # A hash of the exact action, so that approving sends back what was shown.
    code: str


class Snapshot(View):
    note: str
    cases: list[CaseView]
    runs: list[RunView]
    waiting: list[ApprovalView]


class Store(Protocol):
    # Shown on every screen. None when everything is live.
    note: str | None

    def cases(self) -> list[CaseView]: ...

    def runs(self, case_id: str) -> list[RunView]: ...

    def waiting(self) -> list[ApprovalView]: ...

    def approve(self, view: ApprovalView) -> str:
        """Approve exactly what `view` showed. Returns what to tell the person."""
        ...

    def reject(self, view: ApprovalView, reason: str) -> str: ...


CAUSES = {
    "FEE_DEDUCTED": "Gateway fee",
    "REFUND_NETTED": "Refund taken out",
    "DISPUTE_DEDUCTED": "Dispute taken out",
    "SETTLED_LATER": "Settled later",
    "PAID_TWICE": "Paid twice",
    "WRONG_REFERENCE": "Mistyped payment ID",
    "LEDGER_ERROR": "Mistake in the books",
}

STATUSES = {
    "AMOUNT_MISMATCH": "Amounts differ",
    "ACCOUNT_MISMATCH": "Accounts differ",
    "DATE_MISMATCH": "Dates differ",
    "MISSING_IN_LEDGER": "Not in the books",
    "MISSING_IN_GATEWAY": "Not in the settlement",
}

ACTIONS = {
    "RECORD_FEE": "Record the fee",
    "LINK_REFUND": "Link the refund",
    "LINK_DISPUTE": "Link the dispute",
    "WAIT_AND_RECHECK": "Wait and check again",
    "REFUND_ONE_PAYMENT": "Refund one payment",
    "LINK_RECORDS": "Link the records",
    "CORRECT_LEDGER": "Correct the books",
    "SEND_TO_PERSON": "Ask a person",
}

STATES = {
    "proposed": "Proposed",
    "allowed": "Allowed",
    "held": "Waiting for approval",
    "blocked": "Blocked",
    "approved": "Approved",
    "rejected": "Rejected",
    "sending": "Being sent",
    "done": "Refund sent",
    "failed": "Refund failed",
    "unclear": "Unclear, being checked",
}


def cause_names(causes: list[str] | None) -> str:
    if causes is None:
        return "Not looked at yet"
    return ", ".join(CAUSES.get(cause, cause) for cause in causes) or "Unknown"


def standing(case: CaseView) -> str:
    """Where a case stands, in words that say whether somebody has to do something."""
    if case.state is None:
        return "Not looked at yet"
    if case.state == "allowed":
        return {
            "SEND_TO_PERSON": "Needs a person to look",
            "WAIT_AND_RECHECK": "Wait for the money",
            "REFUND_ONE_PAYMENT": "Refund allowed",
        }.get(case.action or "", "Fix allowed")
    return STATES[case.state]


def gap(paise: int) -> str:
    if paise == 0:
        return "None"
    return f"{in_rupees(abs(paise))} {'missing' if paise > 0 else 'extra'}"
