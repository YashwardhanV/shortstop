"""What the screens show, as plain data. It comes from Postgres or from a recording."""

from typing import Protocol

from pydantic import BaseModel, ConfigDict

from shortstop.money import in_rupees


class View(BaseModel):
    model_config = ConfigDict(frozen=True)


class PartView(View):
    """One cause, and how much of the difference it explains."""

    cause: str
    amount_paise: int


class FixView(View):
    id: str
    action: str
    amount_paise: int
    state: str


class CaseView(View):
    id: str
    status: str
    difference_paise: int
    ledger_paise: int | None
    gateway_paise: int | None
    reason: str
    # None until the agent has looked at it. Empty means it said UNKNOWN.
    causes: list[str] | None
    parts: list[PartView]
    # Every fix that was ever proposed for it, the oldest first.
    fixes: list[FixView]


class StepView(View):
    who: str
    title: str
    body: str


class ProofView(View):
    """One record: a sentence of our own, and apart from it what somebody typed."""

    id: str
    says: str
    typed: str | None = None
    # Everything on file, where the sentence leaves something out.
    record: str | None = None


class FindingView(View):
    cause: str
    amount_paise: int
    evidence: list[ProofView]


class EventView(View):
    at: str
    state: str
    actor: str
    detail: str


class ProposalView(View):
    id: str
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


class DisputeRunView(View):
    model: str
    # What to do after code has had its say, and what the model said before that.
    choice: str | None
    model_choice: str | None
    stop_reason: str
    detail: str | None
    why: str | None
    # The message or note that the advice rests on, when the records say otherwise.
    rests_on: ProofView | None
    missing: list[str]
    reply: str | None
    evidence: list[ProofView]
    steps: list[StepView]
    proposals: list[ProposalView]


class DisputeView(View):
    id: str
    complaint: str | None
    amount_paise: int
    raised: str
    answer_by: str
    status: str
    # The newest. None until the agent has looked at it.
    run: DisputeRunView | None


class ApprovalView(View):
    proposal_id: str
    # The case or the dispute that it is about, and the same in words.
    about_id: str
    subject: str
    action: str
    amount_paise: int
    payment_id: str | None
    destination: str | None
    guard_reason: str
    reason: str
    evidence: list[ProofView]
    explanation: str | None
    rests_on: ProofView | None
    # The exact reply to a bank, and its files as PNGs in base64.
    words: str | None
    pictures: list[str]
    # A hash of the exact action, so that approving sends back what was shown.
    code: str

    @property
    def final(self) -> bool:
        """Whether it leaves the building: money, or an answer to a bank."""
        return self.words is not None or self.destination is not None


class Snapshot(View):
    cases: list[CaseView]
    runs: list[RunView]
    waiting: list[ApprovalView]
    disputes: list[DisputeView]


class Store(Protocol):
    # Whether an approval here can lead to a real refund or a real reply.
    sends_money: bool

    def cases(self) -> list[CaseView]: ...

    def runs(self, case_id: str) -> list[RunView]: ...

    def waiting(self) -> list[ApprovalView]: ...

    def disputes(self) -> list[DisputeView]:
        """Those that the agent has looked at come first."""
        ...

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
    "SUBMIT_REPLY": "Fight the dispute",
    "ACCEPT_DISPUTE": "Accept the dispute",
}

STATES = {
    "proposed": "Proposed",
    "allowed": "Allowed",
    "held": "Waiting for approval",
    "blocked": "Blocked",
    "approved": "Approved",
    "rejected": "Rejected",
    "sending": "Being sent",
    "done": "Sent",
    "failed": "Failed",
    "unclear": "Unclear, being checked",
}


COMPLAINTS = {
    "GOODS_NOT_RECEIVED": "Goods not received",
    "REFUND_NOT_PROCESSED": "Refund not processed",
    "CHARGED_TWICE": "Charged twice",
    "NOT_RECOGNISED": "Payment not recognised",
}

CHOICES = {
    "FIGHT": "Fight it",
    "ACCEPT": "Accept it",
    "MORE_PROOF": "Find more proof",
}

PROOF = {
    "DELIVERY_PROOF": "a delivery with a code or a signature",
    "CUSTOMER_CHAT": "a message from the customer",
    "STORE_POLICY": "the shop's policy",
    "REFUND_RECORD": "a refund record",
    "BANK_STATEMENT": "a matching bank entry",
    "AUTHORISATION_LOG": "a login record for the payment",
    "INVOICE": "an invoice for each payment",
    "PAST_PAYMENTS": "two earlier payments",
}

DISPUTE_STATUSES = {
    "open": "Not answered yet",
    "under_review": "The bank is looking at it",
    "lost": "Given back to the customer",
    "won": "The bank decided for the merchant",
    "closed": "Closed",
}


def complaint_name(dispute: DisputeView) -> str:
    return COMPLAINTS.get(dispute.complaint or "", "No reason given")


def cause_names(causes: list[str] | None) -> str:
    if causes is None:
        return "Not looked at yet"
    names = [CAUSES.get(cause, cause) for cause in causes]
    if not names:
        return "Unknown"
    return ", ".join([names[0], *(name[0].lower() + name[1:] for name in names[1:])])


def gap(paise: int) -> str:
    if paise == 0:
        return "None"
    return f"{in_rupees(abs(paise))} {'missing' if paise > 0 else 'extra'}"
