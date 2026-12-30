"""Three plain rules for the easy cases. No AI.

A rule answers only when one cause explains the whole difference to the paisa.
Anything else is left for the agent.
"""

from shortstop.causes import Cause, Part
from shortstop.tools import CaseRow, SettlementLineRow, Toolbox


def explain(tools: Toolbox, case_id: str) -> list[Part] | None:
    """The explanation, or None when the rules can't be sure."""
    found = tools.get_case(case_id).rows
    if not found:
        raise LookupError(f"there is no case {case_id}")
    case = found[0]
    if case.settlement_id is None:
        return None
    if case.status == "MISSING_IN_GATEWAY":
        return settled_later(tools, case, case.settlement_id)
    if case.status == "AMOUNT_MISMATCH":
        return fee_or_single_refund(tools, case, case.settlement_id)
    return None


def settled_later(
    tools: Toolbox, case: CaseRow, settlement_id: str
) -> list[Part] | None:
    """The payment is missing here because a later settlement paid it."""
    paid = [
        line
        for line in lines_about(tools, case.ledger_transaction_id)
        if line.type == "payment"
    ]
    checked = tools.get_settlement_lines(settlement_id).rows
    if len(paid) != 1 or not checked:
        return None
    line, checked_at = paid[0], checked[0].settled_at
    if line.settled_at is None or checked_at is None or line.settled_at <= checked_at:
        return None
    return if_exact(case, Part(Cause.SETTLED_LATER, line.credit, [line.id]))


def fee_or_single_refund(
    tools: Toolbox, case: CaseRow, settlement_id: str
) -> list[Part] | None:
    """The books are missing the fee, or are missing the only refund."""
    if case.ledger_transaction_id is None:
        return None
    entries = tools.find_ledger_entries(case.ledger_transaction_id)
    if entries.more:
        return None
    booked = {entry.entry_type for entry in entries.rows}
    lines = [
        line
        for line in lines_about(tools, case.transaction_id)
        if line.settlement_id == settlement_id
    ]
    payments = [line for line in lines if line.type == "payment"]
    refunds = [line for line in lines if line.type == "refund"]

    if "FEE" not in booked and len(payments) == 1:
        (line,) = payments
        answer = if_exact(case, Part(Cause.FEE_DEDUCTED, line.fee, [line.id]))
        if answer:
            return answer
    if "REFUND" not in booked and len(refunds) == 1:
        (line,) = refunds
        return if_exact(case, Part(Cause.REFUND_NETTED, line.debit, [line.id]))
    return None


def lines_about(tools: Toolbox, payment_id: str | None) -> list[SettlementLineRow]:
    """A payment's settlement lines, or none at all if the list was cut short."""
    if payment_id is None:
        return []
    result = tools.get_settlement_lines(payment_id)
    return [] if result.more else result.rows


def if_exact(case: CaseRow, part: Part) -> list[Part] | None:
    return [part] if part.amount_paise == case.difference_paise else None
