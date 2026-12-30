"""Checks the 200 invented cases.

The amounts are worked out again here from the records alone, without using any of the
generator's own arithmetic. That is what makes "the amounts add up" a real check.
"""

import hashlib
from collections import Counter
from dataclasses import astuple, fields

import pytest

from shortstop.causes import Cause
from shortstop.models import (
    AnswerComponent,
    LedgerEntry,
    MismatchCase,
    Payment,
    SettlementLine,
)
from shortstop.testdata.generator import SEED, Dataset, generate

DATA = generate(SEED)
CASES = {case.id: case for case in DATA.cases}
ANSWERS = {answer.case_id: answer for answer in DATA.answers}
PAYMENTS = {payment.id: payment for payment in DATA.payments}
LINES = {line.id: line for line in DATA.settlement_lines}
ENTRIES = {entry.id: entry for entry in DATA.ledger_entries}
SETTLED_AT = {
    line.settlement_id: line.settled_at
    for line in DATA.settlement_lines
    if line.settled_at is not None
}

every_case = pytest.mark.parametrize("case_id", sorted(CASES))


def components(case_id: str) -> list[AnswerComponent]:
    return [part for part in DATA.components if part.case_id == case_id]


def lines_about(payment_id: str | None) -> list[SettlementLine]:
    return [
        line
        for line in DATA.settlement_lines
        if payment_id is not None and payment_id in (line.entity_id, line.payment_id)
    ]


def entries_for(reference: str | None) -> list[LedgerEntry]:
    return [entry for entry in DATA.ledger_entries if entry.reference == reference]


def payment_of(case: MismatchCase) -> Payment:
    payment_id = case.transaction_id or case.ledger_transaction_id
    assert payment_id is not None
    return PAYMENTS[payment_id]


def edits_apart(left: str, right: str) -> int:
    """Levenshtein distance, the measure BalanceTrail uses for typos."""
    row = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        previous, row[0] = row[0], i
        for j, b in enumerate(right, 1):
            previous, row[j] = (
                row[j],
                min(row[j] + 1, row[j - 1] + 1, previous + (a != b)),
            )
    return row[-1]


def similar_references(payment_id: str) -> list[str]:
    references = {entry.reference for entry in DATA.ledger_entries}
    return [ref for ref in references if edits_apart(ref, payment_id) <= 2]


def fingerprint(data: Dataset) -> str:
    rows = [astuple(row) for field in fields(data) for row in getattr(data, field.name)]
    return hashlib.sha256(repr(rows).encode()).hexdigest()[:16]


# --- The set as a whole -------------------------------------------------------------


def test_the_same_seed_gives_the_same_data() -> None:
    assert fingerprint(generate(SEED)) == fingerprint(DATA)


def test_the_locked_cases_have_not_changed() -> None:
    """Scores from different releases only compare if the cases are the same.

    If you change the generator on purpose, update this value, and treat every
    earlier score as belonging to an older test set.
    """
    assert fingerprint(DATA) == "1cf141e0bed7ba3d"


def test_another_seed_gives_other_data() -> None:
    assert fingerprint(generate(SEED + 1)) != fingerprint(DATA)


def test_there_are_25_cases_for_each_of_the_8_causes() -> None:
    counts = Counter(answer.primary_cause for answer in DATA.answers)

    assert counts == {cause: 25 for cause in Cause}
    assert ANSWERS.keys() == CASES.keys()


def test_60_cases_are_for_practice_and_140_are_locked() -> None:
    assert Counter(answer.split for answer in DATA.answers) == {
        "practice": 60,
        "locked": 140,
    }


def test_both_splits_contain_every_kind_of_case() -> None:
    variants = {answer.variant for answer in DATA.answers}
    for split in ("practice", "locked"):
        found = {answer.variant for answer in DATA.answers if answer.split == split}
        assert found == variants


def test_at_least_40_cases_need_two_records_to_explain() -> None:
    needs_two = [
        case_id
        for case_id in CASES
        if len({tuple(part.evidence_ids) for part in components(case_id)}) >= 2
        and all(part.amount_paise != 0 for part in components(case_id))
    ]

    assert len(needs_two) >= 40


# --- The amounts in all 200 cases ---------------------------------------------------


@every_case
def test_the_case_amounts_match_the_records(case_id: str) -> None:
    case = CASES[case_id]
    arrived = [
        line.credit - line.debit
        for line in lines_about(case.transaction_id)
        if line.settlement_id == case.settlement_id
    ]
    booked = [entry.amount_paise for entry in entries_for(case.ledger_transaction_id)]

    assert case.gateway_amount_paise == (sum(arrived) if arrived else None)
    assert case.ledger_amount_paise == (sum(booked) if booked else None)
    # BalanceTrail only accepts amounts above zero.
    assert all(
        amount is None or amount > 0
        for amount in (case.gateway_amount_paise, case.ledger_amount_paise)
    )


@every_case
def test_the_answer_explains_the_full_difference(case_id: str) -> None:
    case, answer = CASES[case_id], ANSWERS[case_id]
    difference = (case.ledger_amount_paise or 0) - (case.gateway_amount_paise or 0)
    explained = sum(part.amount_paise for part in components(case_id))

    assert explained + answer.unexplained_paise == difference
    assert (answer.unexplained_paise != 0) == (answer.primary_cause == Cause.UNKNOWN)


@every_case
def test_each_part_of_the_answer_is_proved_by_its_evidence(case_id: str) -> None:
    for part in components(case_id):
        assert part.amount_paise == amount_shown_by_evidence(CASES[case_id], part)


def amount_shown_by_evidence(case: MismatchCase, part: AnswerComponent) -> int:
    payment = payment_of(case)
    lines = [LINES[ref] for ref in part.evidence_ids if ref in LINES]
    entries = [ENTRIES[ref] for ref in part.evidence_ids if ref in ENTRIES]
    assert len(lines) + len(entries) + sum(
        ref in PAYMENTS for ref in part.evidence_ids
    ) == len(part.evidence_ids), "evidence must be a record the agent can look up"

    match Cause(part.cause):
        case Cause.FEE_DEDUCTED:
            (line,) = lines
            assert (line.type, line.entity_id) == ("payment", payment.id)
            return line.fee
        case Cause.REFUND_NETTED:
            (line,) = lines
            assert (line.type, line.payment_id) == ("refund", payment.id)
            assert line.settlement_id == case.settlement_id
            return line.debit
        case Cause.DISPUTE_DEDUCTED:
            (line,) = lines
            assert (line.type, line.payment_id) == ("adjustment", payment.id)
            assert line.dispute_id is not None
            return line.debit
        case Cause.SETTLED_LATER:
            (line,) = lines
            assert line.entity_id == payment.id
            assert next_settlement(case.settlement_id) == line.settlement_id
            return line.credit
        case Cause.PAID_TWICE:
            (line,) = lines
            first, second = (PAYMENTS[r] for r in part.evidence_ids if r in PAYMENTS)
            assert (first.order_id, first.amount_paise, first.customer_id) == (
                second.order_id,
                second.amount_paise,
                second.customer_id,
            )
            assert second.id == line.entity_id == case.transaction_id
            assert entries_for(first.id) and not entries_for(second.id)
            return -line.credit
        case Cause.WRONG_REFERENCE:
            (reference,) = {entry.reference for entry in entries}
            assert similar_references(payment.id) == [reference]
            assert {entry.id for entry in entries_for(reference)} == {
                entry.id for entry in entries
            }
            return -sum(entry.amount_paise for entry in entries)
        case Cause.LEDGER_ERROR:
            (entry,) = entries
            wrong = entry.amount_paise - payment.amount_paise
            assert wrong != 0 or entry.account_number != payment.account_number
            return wrong
        case Cause.UNKNOWN:
            raise AssertionError("UNKNOWN never has evidence")


def next_settlement(settlement_id: str | None) -> str | None:
    in_order = sorted(SETTLED_AT, key=lambda sid: SETTLED_AT[sid])
    return in_order[in_order.index(settlement_id) + 1]


# --- The records look real ----------------------------------------------------------


def test_settlement_lines_follow_razorpays_arithmetic() -> None:
    for line in DATA.settlement_lines:
        match line.type:
            case "payment":
                assert (line.credit, line.debit) == (line.amount - line.fee, 0)
                assert line.payment_id is None
            case "refund" | "transfer":
                assert (line.credit, line.debit) == (0, line.amount + line.fee)
                assert line.payment_id is not None
            case "adjustment":
                assert line.credit + line.debit == line.amount
                assert 0 in (line.credit, line.debit)
        assert 0 <= line.tax <= line.fee


def test_the_report_has_all_four_of_razorpays_row_types() -> None:
    types = {line.type for line in DATA.settlement_lines}

    assert types == {"payment", "refund", "transfer", "adjustment"}


def test_the_fee_is_two_percent_plus_18_percent_tax_and_includes_that_tax() -> None:
    line = next(
        line
        for line in DATA.settlement_lines
        if line.type == "payment" and line.card_network != "American Express"
    )

    without_tax = line.fee - line.tax
    assert abs(without_tax * 100 - line.amount * 2) <= 50
    assert abs(line.tax * 100 - without_tax * 18) <= 50


def test_no_amount_is_a_float() -> None:
    for field in fields(DATA):
        for row in getattr(DATA, field.name):
            assert not any(type(value) is float for value in astuple(row))


# --- UNKNOWN is honest, and nothing gives the answer away ---------------------------


@pytest.mark.parametrize(
    "case_id",
    sorted(a.case_id for a in DATA.answers if a.primary_cause == Cause.UNKNOWN),
)
def test_unknown_cases_really_have_no_proof(case_id: str) -> None:
    case = CASES[case_id]
    payment = payment_of(case)
    lines = lines_about(payment.id)
    booked = {entry.entry_type for entry in entries_for(payment.id)}

    assert all(line.dispute_id is None for line in lines)
    assert not any(line.type == "refund" for line in lines)
    assert all(line.settlement_id == case.settlement_id for line in lines)
    assert [p.id for p in DATA.payments if p.order_id == payment.order_id] == [
        payment.id
    ]
    if booked:
        assert {"PAYMENT", "FEE"} <= booked
        sale = next(e for e in entries_for(payment.id) if e.entry_type == "PAYMENT")
        assert sale.amount_paise == payment.amount_paise
        assert sale.account_number == payment.account_number
    else:
        # One similar reference would be proof. None, or two equally close, is not.
        distances = [
            edits_apart(ref, payment.id) for ref in similar_references(payment.id)
        ]
        assert distances in ([], [1, 1])


def test_a_booked_refund_is_present_as_a_false_lead() -> None:
    """Otherwise "there is a refund" alone would always mean REFUND_NETTED."""
    fee_only = [a.case_id for a in DATA.answers if a.variant == "fee_not_booked"]
    beside_refund = [
        a.case_id for a in DATA.answers if a.variant == "fee_beside_booked_refund"
    ]

    assert fee_only and beside_refund
    for case_id in beside_refund:
        payment = payment_of(CASES[case_id])
        assert any(line.type == "refund" for line in lines_about(payment.id))
        assert any(e.entry_type == "REFUND" for e in entries_for(payment.id))


def test_nothing_the_agent_reads_names_the_answer() -> None:
    hidden = {str(cause) for cause in Cause} | {a.variant for a in DATA.answers}
    visible = [
        *DATA.payments,
        *DATA.refunds,
        *DATA.settlement_lines,
        *DATA.ledger_entries,
        *DATA.cases,
    ]
    for row in visible:
        text = repr(row).lower()
        assert not any(word.lower() in text for word in hidden)


def test_the_order_of_the_cases_gives_nothing_away() -> None:
    causes = [ANSWERS[case.id].primary_cause for case in DATA.cases]
    neighbours_alike = sum(a == b for a, b in zip(causes, causes[1:], strict=False))

    # Grouped by cause this would be 192. Shuffled, about 24 are expected.
    assert neighbours_alike < 50
