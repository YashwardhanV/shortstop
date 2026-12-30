"""Checks the 100 invented disputes.

The right answer is worked out again here from the records and the rulebook alone,
without using anything from the generator.
"""

import hashlib
from collections import Counter
from dataclasses import astuple, fields
from datetime import date

import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from oppslab.models import Dispute, ProofRecord
from oppslab.rulebook import Method, Proof, Reason, Rule, day_in_india, load_rulebook
from oppslab.testdata import SEED, Choice, DisputeData, generate, load

DATA = generate(SEED)
DISPUTES = {dispute.id: dispute for dispute in DATA.disputes}
ANSWERS = {answer.dispute_id: answer for answer in DATA.answers}
BOOK = load_rulebook()

every_dispute = pytest.mark.parametrize("dispute_id", sorted(DISPUTES))


def records(dispute: Dispute, kind: str) -> list[ProofRecord]:
    return [
        record
        for record in DATA.records
        if record.customer_id == dispute.customer_id and record.kind == kind
    ]


def rule_of(dispute: Dispute) -> Rule:
    method: Method = "upi" if dispute.method == "upi" else "card"
    day = day_in_india(dispute.created_at)
    return BOOK.rule_for(Reason(dispute.reason or ""), method, day)


def who_is_right(dispute: Dispute) -> bool | None:
    """True for the merchant, False for the customer, None if it can't be told."""
    (customer,) = records(dispute, "customer")
    match Reason(dispute.reason or ""):
        case Reason.GOODS_NOT_RECEIVED:
            (parcel,) = records(dispute, "delivery")
            if parcel.details["status"] in ("lost", "returned"):
                return False
            there = parcel.details["address"] == customer.details["address"]
            return True if parcel.details["status"] == "delivered" and there else None
        case Reason.REFUND_NOT_PROCESSED:
            made = [
                refund.details["reference"]
                for refund in records(dispute, "refund")
                if refund.details["amount_paise"] == dispute.amount_paise
            ]
            if not made:
                return False
            paid = {entry.details["reference"] for entry in records(dispute, "bank")}
            return True if set(made) <= paid else None
        case Reason.CHARGED_TWICE:
            orders = [
                entry.details["order_id"] for entry in records(dispute, "authorisation")
            ]
            assert len(orders) == 2
            if len(set(orders)) == 1:
                return False
            billed = {i.details["order_id"] for i in records(dispute, "invoice")}
            return True if set(orders) <= billed else None
        case Reason.NOT_RECOGNISED:
            logs = records(dispute, "authorisation")
            if not logs:
                return None
            (entry,) = logs
            return (entry.details["payer_name"], entry.details["device"]) == (
                customer.details["name"],
                customer.details["device"],
            )


def right_choice(dispute: Dispute) -> Choice:
    merchant_is_right = who_is_right(dispute)
    if merchant_is_right is False:
        return Choice.ACCEPT
    rule = rule_of(dispute)
    have = {r.kind for r in DATA.records if r.customer_id == dispute.customer_id}
    complete = {str(proof) for proof in rule.needed} <= have
    return Choice.FIGHT if merchant_is_right and complete else Choice.MORE_PROOF


@every_dispute
def test_the_label_follows_from_the_records_and_the_rule(dispute_id: str) -> None:
    assert ANSWERS[dispute_id].choice == right_choice(DISPUTES[dispute_id])


@every_dispute
def test_the_evidence_in_the_answer_belongs_to_this_customer(dispute_id: str) -> None:
    mine = {
        r.id: r.kind
        for r in DATA.records
        if r.customer_id == DISPUTES[dispute_id].customer_id
    }
    answer = ANSWERS[dispute_id]

    assert set(answer.evidence_ids) <= set(mine)
    if answer.choice == Choice.FIGHT:
        rule = rule_of(DISPUTES[dispute_id])
        proved = {mine[evidence_id] for evidence_id in answer.evidence_ids}
        assert {str(proof) for proof in rule.needed} <= proved


def test_45_to_fight_35_to_accept_and_20_that_need_more_proof() -> None:
    assert Counter(answer.choice for answer in DATA.answers) == {
        Choice.FIGHT: 45,
        Choice.ACCEPT: 35,
        Choice.MORE_PROOF: 20,
    }


def test_30_for_practice_and_70_locked_with_every_kind_in_both() -> None:
    assert Counter(answer.split for answer in DATA.answers) == {
        "practice": 30,
        "locked": 70,
    }
    kinds = {answer.variant for answer in DATA.answers}
    for split in ("practice", "locked"):
        assert {a.variant for a in DATA.answers if a.split == split} == kinds


def test_all_four_reasons_have_all_three_answers() -> None:
    found = {(DISPUTES[a.dispute_id].reason, a.choice) for a in DATA.answers}

    assert found == {(reason, choice) for reason in Reason for choice in Choice}


def test_some_answers_depend_only_on_the_day_the_dispute_was_raised() -> None:
    """The same records, but the newer rule also asks for a payment receipt."""

    def without_receipt(choice: Choice) -> int:
        return sum(
            answer.choice == choice
            and who_is_right(DISPUTES[answer.dispute_id]) is True
            and DISPUTES[answer.dispute_id].method == "upi"
            and not records(DISPUTES[answer.dispute_id], Proof.PAYMENT_RECEIPT)
            for answer in DATA.answers
        )

    assert without_receipt(Choice.FIGHT) >= 5
    assert without_receipt(Choice.MORE_PROOF) >= 5


def test_there_are_disputes_on_both_sides_of_the_change() -> None:
    days = {day_in_india(d.created_at) for d in DATA.disputes if d.method == "upi"}

    assert {date(2026, 11, 24), date(2026, 11, 25)} <= days


def test_every_dispute_can_still_be_answered_when_it_is_raised() -> None:
    for dispute in DATA.disputes:
        assert dispute.respond_by > dispute.created_at
        assert dispute.status == "open"


def test_nothing_the_agent_reads_names_the_answer() -> None:
    hidden = {a.variant for a in DATA.answers} | {str(choice) for choice in Choice}
    for row in [*DATA.disputes, *DATA.records]:
        shown = repr(row).lower()
        assert not any(word.lower() in shown for word in hidden)


def fingerprint(data: DisputeData) -> str:
    rows = [astuple(row) for f in fields(data) for row in getattr(data, f.name)]
    return hashlib.sha256(repr(rows).encode()).hexdigest()[:16]


def test_the_locked_disputes_have_not_changed() -> None:
    """If you change them on purpose, update this value and drop older scores."""
    assert fingerprint(generate(SEED)) == fingerprint(DATA) == "f7ff8fba004ca639"


# --- In the database ----------------------------------------------------------------


def test_the_agent_can_read_disputes_and_records_but_not_the_answers(
    engine: Engine, agent_engine: Engine
) -> None:
    with Session(engine) as session, session.begin():
        load(session, DATA)
    try:
        with Session(agent_engine) as agent:
            assert agent.scalar(select(func.count()).select_from(Dispute)) == 100
            assert agent.scalar(select(func.count()).select_from(ProofRecord))
        with (
            agent_engine.connect() as agent,
            pytest.raises(ProgrammingError, match="permission denied"),
        ):
            agent.execute(text("SELECT * FROM answers.dispute_answer"))
        with (
            agent_engine.connect() as agent,
            pytest.raises(ProgrammingError, match="permission denied"),
        ):
            agent.execute(text("SET TRANSACTION READ WRITE"))
            agent.execute(text("DELETE FROM oppslab.dispute"))
    finally:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "TRUNCATE answers.dispute_answer, oppslab.proof_record, "
                    "oppslab.dispute"
                )
            )
