from dataclasses import dataclass
from enum import StrEnum


class Cause(StrEnum):
    """Why a settlement and the books disagree."""

    FEE_DEDUCTED = "FEE_DEDUCTED"
    REFUND_NETTED = "REFUND_NETTED"
    DISPUTE_DEDUCTED = "DISPUTE_DEDUCTED"
    SETTLED_LATER = "SETTLED_LATER"
    PAID_TWICE = "PAID_TWICE"
    WRONG_REFERENCE = "WRONG_REFERENCE"
    LEDGER_ERROR = "LEDGER_ERROR"
    UNKNOWN = "UNKNOWN"


class Action(StrEnum):
    """What should be done about it."""

    RECORD_FEE = "RECORD_FEE"
    LINK_REFUND = "LINK_REFUND"
    LINK_DISPUTE = "LINK_DISPUTE"
    WAIT_AND_RECHECK = "WAIT_AND_RECHECK"
    REFUND_ONE_PAYMENT = "REFUND_ONE_PAYMENT"
    LINK_RECORDS = "LINK_RECORDS"
    CORRECT_LEDGER = "CORRECT_LEDGER"
    SEND_TO_PERSON = "SEND_TO_PERSON"
    # The two answers to a payment dispute, from OppsLab.
    SUBMIT_REPLY = "SUBMIT_REPLY"
    ACCEPT_DISPUTE = "ACCEPT_DISPUTE"


RIGHT_ACTION = {
    Cause.FEE_DEDUCTED: Action.RECORD_FEE,
    Cause.REFUND_NETTED: Action.LINK_REFUND,
    Cause.DISPUTE_DEDUCTED: Action.LINK_DISPUTE,
    Cause.SETTLED_LATER: Action.WAIT_AND_RECHECK,
    Cause.PAID_TWICE: Action.REFUND_ONE_PAYMENT,
    Cause.WRONG_REFERENCE: Action.LINK_RECORDS,
    Cause.LEDGER_ERROR: Action.CORRECT_LEDGER,
    Cause.UNKNOWN: Action.SEND_TO_PERSON,
}


@dataclass(frozen=True)
class Part:
    """One cause, the amount of the difference it explains, and the proof."""

    cause: Cause
    amount_paise: int
    evidence_ids: list[str]
