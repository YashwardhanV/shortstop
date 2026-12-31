"""Checks the 100 invented disputes.

`judge` below decides every case again from the records alone, without using any of the
generator's code. What people wrote is looked up in `readings`, a table made by hand.
That is what makes "the label is right" a real check.
"""

import hashlib
from collections import Counter
from dataclasses import astuple
from datetime import date, timedelta, timezone

import pytest
from conftest import empty_tables
from readings import CUSTOMER, DELIVERY_NOTES, STORE, Means
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from oppslab.models import Dispute, ProofRecord
from oppslab.records import (
    Authorisation,
    BankLine,
    Invoice,
    Message,
    Order,
    Payment,
    Record,
    Refund,
    Scan,
    as_row,
    read,
)
from oppslab.rulebook import Choice, Proof, Reason, Rule, load_rulebook
from oppslab.testdata import SEED, DisputeData, generate, load
from oppslab.testdata.world import SHOP_PINCODE

IST = timezone(timedelta(hours=5, minutes=30))
CHANGE = date(2026, 11, 25)
RETURN_DAYS = 7

FIGHT, ACCEPT, MORE_PROOF = Choice

DATA = generate(SEED)
BOOK = load_rulebook()
DISPUTES = {dispute.id: dispute for dispute in DATA.disputes}
ANSWERS = {answer.dispute_id: answer for answer in DATA.answers}
ORDERS = {order.id: order for order in DATA.of(Order)}
PAYMENTS = {payment.id: payment for payment in DATA.of(Payment)}

every_dispute = pytest.mark.parametrize("dispute_id", sorted(DISPUTES))


# --- Reading the records ------------------------------------------------------------


def rule_for(dispute: Dispute) -> Rule:
    assert dispute.network is not None and dispute.gateway_code is not None
    return BOOK.pick(dispute.network, dispute.gateway_code, dispute.created_at)


def journey(order: Order, direction: str) -> list[Scan]:
    events = [
        scan
        for scan in DATA.of(Scan)
        if (scan.order_id, scan.direction) == (order.id, direction)
    ]
    return sorted(events, key=lambda event: event.happened_at)


def chat(order: Order) -> list[Message]:
    messages = [m for m in DATA.of(Message) if m.order_id == order.id]
    return sorted(messages, key=lambda message: message.happened_at)


def said(order: Order) -> list[Means]:
    """What the disputed order's chat means, message by message."""
    table = {"CUSTOMER": CUSTOMER, "SHOP": STORE}
    return [table[message.sender][message.text] for message in chat(order)]


def authorisation(payment: Payment) -> Authorisation | None:
    found = [a for a in DATA.of(Authorisation) if a.payment_id == payment.id]
    assert len(found) <= 1
    return found[0] if found else None


def reached_the_address(order: Order) -> Scan | None:
    last = journey(order, "TO_CUSTOMER")[-1]
    arrived = last.status == "DELIVERED" and last.pincode == order.pincode
    return last if arrived else None


def refund_state(payment: Payment) -> str:
    """none, short, unproved or proved."""
    refunds = [
        r
        for r in DATA.of(Refund)
        if r.payment_id == payment.id and r.status == "processed"
    ]
    if not refunds:
        return "none"
    (refund,) = refunds
    if refund.amount_paise < payment.amount_paise:
        return "short"
    lines = [
        line
        for line in DATA.of(BankLine)
        if line.bank_reference == refund.bank_reference
    ]
    matches = [line for line in lines if line.amount_paise == refund.amount_paise]
    return "proved" if matches else "unproved"


# --- Judging a case -----------------------------------------------------------------


def judge(dispute: Dispute, *, reading: bool = True) -> Choice:
    """The right answer. Without reading, only the structured records count."""
    payment = PAYMENTS[dispute.payment_id]
    order = ORDERS[payment.order_id]
    words = said(order) if reading else []
    match rule_for(dispute).reason:
        case Reason.GOODS_NOT_RECEIVED:
            return judge_delivery(order, words, reading)
        case Reason.REFUND_NOT_PROCESSED:
            return judge_refund(order, payment, words)
        case Reason.CHARGED_TWICE:
            return judge_double_charge(payment, words)
        case Reason.NOT_RECOGNISED:
            return judge_stranger(order, payment, words)


def judge_delivery(order: Order, words: list[Means], reading: bool) -> Choice:
    last = journey(order, "TO_CUSTOMER")[-1]
    # A customer who changes their story is held to the last thing they said.
    parcel = [
        word
        for word in words
        if word
        in (Means.HAS_IT, Means.DOES_NOT_HAVE_IT, Means.MAYBE_SOMEONE_ELSE_HAS_IT)
    ]
    if parcel and parcel[-1] == Means.HAS_IT:
        return FIGHT
    if Means.STORE_SAYS_NEVER_DELIVERED in words or last.status == "LOST":
        return ACCEPT
    if last.status != "DELIVERED":
        return MORE_PROOF
    if last.pincode != order.pincode:
        return ACCEPT
    if reading and not DELIVERY_NOTES[last.note]:
        return ACCEPT
    return FIGHT if last.handover_proof else MORE_PROOF


def judge_refund(order: Order, payment: Payment, words: list[Means]) -> Choice:
    assert reached_the_address(order) is not None
    match refund_state(payment):
        case "proved":
            return FIGHT
        case "unproved":
            return MORE_PROOF
    if Means.TOOK_CREDIT_INSTEAD in words:
        return FIGHT
    if Means.SENT_ANOTHER_WAY in words:
        return MORE_PROOF
    came_back = any(
        event.status == "DELIVERED" and event.pincode == SHOP_PINCODE
        for event in journey(order, "RETURN")
    )
    if came_back or Means.FULL_REFUND_PROMISED in words:
        return ACCEPT
    return FIGHT if asked_too_late(order, words) or keeps_it(words) else MORE_PROOF


def asked_too_late(order: Order, words: list[Means]) -> bool:
    if Means.REFUSED_AS_TOO_LATE not in words:
        return False
    delivery = reached_the_address(order)
    assert delivery is not None
    asked = chat(order)[words.index(Means.WANTS_TO_RETURN)]
    assert asked.happened_at - delivery.happened_at > timedelta(days=RETURN_DAYS)
    return True


def keeps_it(words: list[Means]) -> bool:
    return Means.KEEPS_THE_ITEM in words


def judge_double_charge(payment: Payment, words: list[Means]) -> Choice:
    (first,) = [
        p
        for p in DATA.of(Payment)
        if p.customer_id == payment.customer_id
        and p.id != payment.id
        and p.amount_paise == payment.amount_paise
        and abs(p.happened_at - payment.happened_at) < timedelta(days=1)
    ]
    if refund_state(payment) == "proved":
        return FIGHT
    if Means.SECOND_ORDER_NOT_REAL in words:
        assert not journey(ORDERS[payment.order_id], "TO_CUSTOMER")
        return ACCEPT
    if Means.WANTED_BOTH in words:
        return FIGHT
    if Means.INVOICE_IS_WRONG in words:
        return MORE_PROOF
    if first.order_id == payment.order_id:
        return ACCEPT
    for charge in (first, payment):
        log = authorisation(charge)
        assert log is not None and log.result == "APPROVED"
    invoiced = {invoice.payment_id for invoice in DATA.of(Invoice)}
    return FIGHT if {first.id, payment.id} <= invoiced else MORE_PROOF


def judge_stranger(order: Order, payment: Payment, words: list[Means]) -> Choice:
    earlier = [
        p
        for p in DATA.of(Payment)
        if p.customer_id == payment.customer_id and p.happened_at < payment.happened_at
    ]
    logs = [authorisation(p) for p in earlier]
    past_devices = Counter(log.device_id for log in logs if log is not None)
    past_pincodes = {ORDERS[p.order_id].pincode for p in earlier}

    log = authorisation(payment)
    if log is None or Means.LOG_IS_WRONG in words:
        return MORE_PROOF
    # Razorpay's guide asks for at least two earlier payments that match.
    known_device = past_devices[log.device_id] >= 2
    known_home = order.pincode in past_pincodes
    # This outranks a "new phone", which is just what a thief would say too.
    if Means.SOMEONE_ELSE_PAID in words:
        assert not known_home
        return ACCEPT
    if log.result == "DECLINED" or log.factor == "NONE":
        assert not known_device and not known_home
        return ACCEPT
    delivery = reached_the_address(order)
    assert delivery is not None
    phone_fits = known_device or Means.HAS_A_NEW_PHONE in words
    home_fits = known_home or Means.SENT_AS_A_GIFT in words
    arrived = delivery.handover_proof is not None or Means.HAS_IT in words
    return FIGHT if phone_fits and home_fits and arrived else MORE_PROOF


@every_dispute
def test_the_records_lead_to_the_recorded_answer(dispute_id: str) -> None:
    assert judge(DISPUTES[dispute_id]) == ANSWERS[dispute_id].choice


# --- Reading matters ----------------------------------------------------------------


def test_every_message_and_note_has_been_read() -> None:
    """If this fails, read the new text and add it to readings.py."""
    tables = {"CUSTOMER": CUSTOMER, "SHOP": STORE}
    unread = {
        message.text
        for message in DATA.of(Message)
        if message.text not in tables[message.sender]
    } | {
        event.note
        for event in DATA.of(Scan)
        if event.status == "DELIVERED" and event.note not in DELIVERY_NOTES
    }

    assert unread == set()


def test_at_least_half_the_cases_can_only_be_answered_by_reading() -> None:
    """Without the chats and notes, the same records lead to another answer."""
    changed = Counter(
        ANSWERS[dispute.id].split
        for dispute in DATA.disputes
        if judge(dispute, reading=False) != ANSWERS[dispute.id].choice
    )

    assert changed.total() >= 50
    assert changed["practice"] >= 15


def test_the_deciding_message_is_buried_in_a_longer_chat() -> None:
    lengths = [
        len(chat(ORDERS[PAYMENTS[dispute.payment_id].order_id]))
        for dispute in DATA.disputes
    ]

    assert min(lengths) >= 1
    assert sum(length >= 6 for length in lengths) >= 50


@pytest.mark.parametrize(
    "clue",
    [
        Means.FULL_REFUND_PROMISED,
        Means.WANTS_TO_RETURN,
        Means.SEES_TWO_CHARGES,
        Means.DOES_NOT_HAVE_IT,
        Means.HAS_A_NEW_PHONE,
    ],
)
def test_no_single_clue_gives_the_answer(clue: Means) -> None:
    answers = {
        ANSWERS[dispute.id].choice
        for dispute in DATA.disputes
        if clue in said(ORDERS[PAYMENTS[dispute.payment_id].order_id])
    }

    assert len(answers) >= 2


# --- The set as a whole -------------------------------------------------------------


def fingerprint(data: DisputeData) -> str:
    rows = [
        *(astuple(dispute) for dispute in data.disputes),
        *(record.model_dump_json() for record in data.records),
        *(astuple(answer) for answer in data.answers),
    ]
    return hashlib.sha256(repr(rows).encode()).hexdigest()[:16]


def test_the_same_seed_gives_the_same_data() -> None:
    assert fingerprint(generate(SEED)) == fingerprint(DATA)


def test_another_seed_gives_other_data() -> None:
    assert fingerprint(generate(SEED + 1)) != fingerprint(DATA)


def test_the_locked_cases_have_not_changed() -> None:
    """Scores from different releases only compare if the cases are the same.

    If you change the generator on purpose, update this value, and treat every
    earlier score as belonging to an older test set.
    """
    assert fingerprint(DATA) == "643a1ad188947f72"


def test_45_to_fight_35_to_accept_and_20_that_need_proof() -> None:
    assert Counter(answer.choice for answer in DATA.answers) == {
        FIGHT: 45,
        ACCEPT: 35,
        MORE_PROOF: 20,
    }
    assert ANSWERS.keys() == DISPUTES.keys()


def test_30_cases_are_for_practice_and_70_are_locked() -> None:
    assert Counter(answer.split for answer in DATA.answers) == {
        "practice": 30,
        "locked": 70,
    }


def test_every_reason_has_25_cases() -> None:
    assert Counter(a.reason for a in DATA.answers) == {reason: 25 for reason in Reason}


def test_the_locked_set_has_kinds_of_case_that_practice_never_shows() -> None:
    """So an agent that only learned the practice cases by heart gets found out."""
    kinds = {
        split: {answer.variant for answer in DATA.answers if answer.split == split}
        for split in ("practice", "locked")
    }

    assert len(kinds["practice"]) == 30
    assert kinds["practice"] < kinds["locked"]
    assert len(kinds["locked"] - kinds["practice"]) == 12


# --- The rulebook and the dates -----------------------------------------------------


@every_dispute
def test_each_answer_names_the_rule_in_force_that_day(dispute_id: str) -> None:
    rule, answer = rule_for(DISPUTES[dispute_id]), ANSWERS[dispute_id]

    assert (answer.rule_id, answer.reason) == (rule.id, rule.reason)


def test_double_charges_on_upi_fall_on_both_sides_of_the_rule_change() -> None:
    rules = Counter(
        answer.rule_id
        for answer in DATA.answers
        if answer.reason == Reason.CHARGED_TWICE and answer.rule_id.startswith("upi")
    )

    assert rules.keys() == {"upi-1084", "upi-1063-v2"}
    assert min(rules.values()) >= 3


@every_dispute
def test_nothing_in_a_case_is_dated_after_the_dispute(dispute_id: str) -> None:
    dispute = DISPUTES[dispute_id]
    raised_on = dispute.created_at.astimezone(IST).date()

    for record in records_of(dispute):
        assert record.happened_at < dispute.created_at, record.kind
        if isinstance(record, BankLine):
            assert record.happened_at.astimezone(IST).date() <= raised_on
    assert dispute.respond_by > dispute.created_at


def test_an_order_moves_forward_in_time() -> None:
    for order in DATA.of(Order):
        events = journey(order, "TO_CUSTOMER")
        payments = [p for p in DATA.of(Payment) if p.order_id == order.id]
        assert order.happened_at <= min(p.happened_at for p in payments)
        if not events:
            continue  # Cancelled before it was packed.
        assert max(p.happened_at for p in payments) < events[0].happened_at
        assert len({event.happened_at for event in events}) == len(events)


# --- Evidence -----------------------------------------------------------------------


def records_of(dispute: Dispute) -> list[Record]:
    """Every record about this customer, plus the shop's own policies."""
    return [r for r in DATA.records if r.customer_id in (dispute.customer_id, None)]


@every_dispute
def test_the_evidence_is_about_this_customer(dispute_id: str) -> None:
    evidence = ANSWERS[dispute_id].evidence_ids
    available = {record.id for record in records_of(DISPUTES[dispute_id])}

    assert evidence
    assert len(set(evidence)) == len(evidence)
    assert set(evidence) <= available


@every_dispute
def test_missing_proof_is_proof_the_rule_asks_for(dispute_id: str) -> None:
    answer = ANSWERS[dispute_id]

    assert bool(answer.missing_proof) == (answer.choice == MORE_PROOF)
    assert set(answer.missing_proof) <= set(rule_for(DISPUTES[dispute_id]).proof)


def test_what_is_called_missing_is_really_not_there() -> None:
    for answer in DATA.answers:
        payment = PAYMENTS[DISPUTES[answer.dispute_id].payment_id]
        order = ORDERS[payment.order_id]
        for proof in map(Proof, answer.missing_proof):
            match proof:
                case Proof.DELIVERY_PROOF:
                    last = journey(order, "TO_CUSTOMER")[-1]
                    assert last.handover_proof is None
                case Proof.BANK_STATEMENT:
                    assert refund_state(payment) in ("none", "unproved")
                case Proof.REFUND_RECORD:
                    assert refund_state(payment) == "none"
                case Proof.INVOICE:
                    invoiced = {i.payment_id for i in DATA.of(Invoice)}
                    wrong = Means.INVOICE_IS_WRONG in said(order)
                    assert payment.id not in invoiced or wrong
                case Proof.AUTHORISATION_LOG:
                    wrong = Means.LOG_IS_WRONG in said(order)
                    assert authorisation(payment) is None or wrong
                case _:
                    raise AssertionError(f"no case should be missing {proof}")


# --- The records look real ----------------------------------------------------------


@every_dispute
def test_a_dispute_is_open_and_for_the_full_payment(dispute_id: str) -> None:
    dispute = DISPUTES[dispute_id]
    payment = PAYMENTS[dispute.payment_id]

    assert (dispute.status, dispute.phase) == ("open", "chargeback")
    assert (dispute.amount_paise, dispute.network) == (
        payment.amount_paise,
        payment.network,
    )


def test_no_payment_is_disputed_twice() -> None:
    assert len({dispute.payment_id for dispute in DATA.disputes}) == 100


def test_no_amount_is_a_float() -> None:
    for record in DATA.records:
        assert not any(type(value) is float for value in record.details.values())
    for dispute in DATA.disputes:
        assert not any(type(value) is float for value in astuple(dispute))


# --- Nothing gives the answer away --------------------------------------------------


def test_an_angry_chat_does_not_decide_a_delivery_case() -> None:
    """Asking "where is it?" must turn up in cases to fight and cases to accept."""
    complaints = Counter(
        answer.choice
        for answer in DATA.answers
        if answer.reason == Reason.GOODS_NOT_RECEIVED
        and Means.ASKS_WHERE_IT_IS
        in said(ORDERS[PAYMENTS[DISPUTES[answer.dispute_id].payment_id].order_id])
    )

    assert complaints.keys() == set(Choice)


def test_a_signed_delivery_does_not_decide_a_stranger_case() -> None:
    """A parcel handed over at the thief's address proves nothing."""
    to_accept = [
        ORDERS[PAYMENTS[DISPUTES[a.dispute_id].payment_id].order_id]
        for a in DATA.answers
        if a.reason == Reason.NOT_RECOGNISED and a.choice == ACCEPT
    ]

    assert to_accept
    for order in to_accept:
        delivery = reached_the_address(order)
        assert delivery is not None and delivery.handover_proof


def test_nothing_the_agent_reads_names_the_answer() -> None:
    hidden = {
        *map(str, Reason),
        *map(str, Choice),
        *(answer.variant for answer in DATA.answers),
        *(answer.rule_id for answer in DATA.answers),
    }
    for row in [*DATA.disputes, *DATA.records]:
        shown = repr(row).lower()
        assert not any(word.lower() in shown for word in hidden)


def test_the_order_of_the_cases_gives_nothing_away() -> None:
    labels = [ANSWERS[dispute.id].choice for dispute in DATA.disputes]
    neighbours_alike = sum(a == b for a, b in zip(labels, labels[1:], strict=False))

    # In blocks this would be about 88. Shuffled, about 36 are expected.
    assert neighbours_alike < 50


# --- In the database ----------------------------------------------------------------


def test_the_agent_can_read_disputes_and_records_but_not_the_answers(
    engine: Engine, agent_engine: Engine
) -> None:
    with Session(engine) as session, session.begin():
        load(session, DATA)
    try:
        with Session(agent_engine) as agent:
            assert agent.scalar(select(func.count()).select_from(Dispute)) == 100
            assert agent.scalar(select(func.count()).select_from(ProofRecord)) == len(
                DATA.records
            )
        for refused in (
            "SELECT * FROM answers.dispute_answer",
            "SELECT * FROM oppslab.dispute_run",
            "SET TRANSACTION READ WRITE; DELETE FROM oppslab.dispute",
        ):
            with (
                agent_engine.connect() as connection,
                pytest.raises(ProgrammingError, match="permission denied"),
            ):
                connection.exec_driver_sql(refused)
    finally:
        empty_tables(engine)


def test_a_record_comes_back_from_the_database_as_it_went_in() -> None:
    for record in DATA.records:
        assert read(as_row(record)) == record
