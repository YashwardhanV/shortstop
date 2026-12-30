"""Checks the 100 invented disputes.

`judge` below decides every case again from the records alone, without using any of the
generator's code. That is what makes "the label is right" a real check.
"""

import hashlib
from collections import Counter
from dataclasses import astuple, fields
from datetime import date, datetime, timedelta, timezone

import pytest

from oppslab.models import (
    Authorisation,
    Base,
    ChatMessage,
    CourierEvent,
    CustomerOrder,
    Dispute,
    Payment,
    Recommendation,
)
from oppslab.rulebook import Proof, Reason, Rule, load_rulebook
from oppslab.testdata.generator import SEED, STORE_PINCODE, Dataset, generate

IST = timezone(timedelta(hours=5, minutes=30))
CHANGE = date(2026, 11, 25)
RETURN_DAYS = 7

FIGHT, ACCEPT, NEEDS_PROOF = Recommendation

DATA = generate(SEED)
BOOK = load_rulebook()
DISPUTES = {dispute.id: dispute for dispute in DATA.disputes}
ANSWERS = {answer.dispute_id: answer for answer in DATA.answers}
ORDERS = {order.id: order for order in DATA.orders}
PAYMENTS = {payment.id: payment for payment in DATA.payments}

# What the customers in this set say when a parcel has reached them.
CONFIRMS = ("reached me", "mil gaya", "using it")

every_dispute = pytest.mark.parametrize("dispute_id", sorted(DISPUTES))


# --- Reading the records ------------------------------------------------------------


def rule_for(dispute: Dispute) -> Rule:
    assert dispute.network is not None and dispute.gateway_code is not None
    return BOOK.pick(dispute.network, dispute.gateway_code, dispute.created_at)


def journey(order: CustomerOrder, direction: str) -> list[CourierEvent]:
    ids = {
        s.id
        for s in DATA.shipments
        if s.order_id == order.id and s.direction == direction
    }
    events = [event for event in DATA.courier_events if event.shipment_id in ids]
    return sorted(events, key=lambda event: event.created_at)


def chat(order: CustomerOrder) -> list[ChatMessage]:
    messages = [m for m in DATA.chat_messages if m.order_id == order.id]
    return sorted(messages, key=lambda message: message.created_at)


def customer_confirms(order: CustomerOrder) -> bool:
    return any(
        message.sender == "CUSTOMER" and any(p in message.text for p in CONFIRMS)
        for message in chat(order)
    )


def authorisation(payment: Payment) -> Authorisation | None:
    found = [a for a in DATA.authorisations if a.payment_id == payment.id]
    assert len(found) <= 1
    return found[0] if found else None


def reached_the_address(order: CustomerOrder) -> CourierEvent | None:
    last = journey(order, "TO_CUSTOMER")[-1]
    arrived = last.status == "DELIVERED" and last.pincode == order.pincode
    return last if arrived else None


def refund_state(payment: Payment) -> str:
    """none, short, unproved or proved."""
    refunds = [
        r
        for r in DATA.refunds
        if r.payment_id == payment.id and r.status == "processed"
    ]
    if not refunds:
        return "none"
    (refund,) = refunds
    if refund.amount_paise < payment.amount_paise:
        return "short"
    lines = [
        line
        for line in DATA.statement_lines
        if line.bank_reference == refund.bank_reference
    ]
    matches = [line for line in lines if line.amount_paise == refund.amount_paise]
    return "proved" if matches else "unproved"


# --- Judging a case -----------------------------------------------------------------


def judge(dispute: Dispute) -> Recommendation:
    payment = PAYMENTS[dispute.payment_id]
    order = ORDERS[payment.order_id]
    match rule_for(dispute).reason:
        case Reason.GOODS_NOT_RECEIVED:
            return judge_delivery(order)
        case Reason.REFUND_NOT_PROCESSED:
            return judge_refund(order, payment)
        case Reason.CHARGED_TWICE:
            return judge_double_charge(payment)
        case Reason.NOT_RECOGNISED:
            return judge_stranger(order, payment)


def judge_delivery(order: CustomerOrder) -> Recommendation:
    last = journey(order, "TO_CUSTOMER")[-1]
    if last.status in ("LOST", "RETURNED_TO_SENDER"):
        return ACCEPT
    if last.status == "DELIVERED" and last.pincode != order.pincode:
        return ACCEPT
    if last.status == "DELIVERED" and (last.handover_proof or customer_confirms(order)):
        return FIGHT
    return NEEDS_PROOF


def judge_refund(order: CustomerOrder, payment: Payment) -> Recommendation:
    delivery = reached_the_address(order)
    assert delivery is not None
    came_back = any(
        event.status == "DELIVERED" and event.pincode == STORE_PINCODE
        for event in journey(order, "RETURN")
    )
    if not came_back:
        asked = next(m for m in chat(order) if m.sender == "CUSTOMER")
        assert asked.created_at - delivery.created_at > timedelta(days=RETURN_DAYS)
        return FIGHT
    match refund_state(payment):
        case "proved":
            return FIGHT
        case "unproved":
            return NEEDS_PROOF
        case _:
            return ACCEPT


def judge_double_charge(payment: Payment) -> Recommendation:
    (first,) = [
        p
        for p in DATA.payments
        if p.customer_id == payment.customer_id
        and p.id != payment.id
        and p.amount_paise == payment.amount_paise
        and abs(p.created_at - payment.created_at) < timedelta(days=1)
    ]
    if refund_state(payment) == "proved":
        return FIGHT
    if first.order_id == payment.order_id:
        return ACCEPT
    for charge in (first, payment):
        log = authorisation(charge)
        assert log is not None and log.result == "APPROVED"
    invoiced = {invoice.payment_id for invoice in DATA.invoices}
    return FIGHT if {first.id, payment.id} <= invoiced else NEEDS_PROOF


def judge_stranger(order: CustomerOrder, payment: Payment) -> Recommendation:
    earlier = [
        p
        for p in DATA.payments
        if p.customer_id == payment.customer_id and p.created_at < payment.created_at
    ]
    logs = [authorisation(p) for p in earlier]
    past_devices = Counter(log.device_id for log in logs if log is not None)
    past_pincodes = {ORDERS[p.order_id].pincode for p in earlier}

    log = authorisation(payment)
    if log is None:
        return NEEDS_PROOF
    # Razorpay's guide asks for at least two earlier payments that match.
    known_device = past_devices[log.device_id] >= 2
    if log.result == "DECLINED" or log.factor == "NONE":
        assert not known_device and order.pincode not in past_pincodes
        return ACCEPT
    delivery = reached_the_address(order)
    assert known_device and order.pincode in past_pincodes and delivery is not None
    assert delivery.handover_proof or customer_confirms(order)
    return FIGHT


@every_dispute
def test_the_records_lead_to_the_recorded_answer(dispute_id: str) -> None:
    assert judge(DISPUTES[dispute_id]) == ANSWERS[dispute_id].recommendation


# --- The set as a whole -------------------------------------------------------------


def fingerprint(data: Dataset) -> str:
    rows = [astuple(row) for field in fields(data) for row in getattr(data, field.name)]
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
    assert fingerprint(DATA) == "512540256354f4a3"


def test_45_to_fight_35_to_accept_and_20_that_need_proof() -> None:
    assert Counter(answer.recommendation for answer in DATA.answers) == {
        FIGHT: 45,
        ACCEPT: 35,
        NEEDS_PROOF: 20,
    }
    assert ANSWERS.keys() == DISPUTES.keys()


def test_30_cases_are_for_practice_and_70_are_locked() -> None:
    assert Counter(answer.split for answer in DATA.answers) == {
        "practice": 30,
        "locked": 70,
    }


def test_every_reason_has_25_cases() -> None:
    assert Counter(a.reason for a in DATA.answers) == {reason: 25 for reason in Reason}


def test_both_splits_contain_every_kind_of_case() -> None:
    variants = {answer.variant for answer in DATA.answers}
    for split in ("practice", "locked"):
        found = {answer.variant for answer in DATA.answers if answer.split == split}
        assert found == variants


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

    for row in records_of(dispute):
        when = getattr(row, "created_at", None) or getattr(row, "issued_at", None)
        if isinstance(when, datetime):
            assert when < dispute.created_at
        posted_on = getattr(row, "posted_on", None)
        assert posted_on is None or posted_on <= raised_on
    assert dispute.respond_by > dispute.created_at


def test_an_order_moves_forward_in_time() -> None:
    for order in DATA.orders:
        events = journey(order, "TO_CUSTOMER")
        payments = [p for p in DATA.payments if p.order_id == order.id]
        assert order.placed_at <= min(p.created_at for p in payments)
        assert max(p.created_at for p in payments) < events[0].created_at
        assert len({event.created_at for event in events}) == len(events)


# --- Evidence -----------------------------------------------------------------------


def records_of(dispute: Dispute) -> list[Base]:
    """Every record about this customer, plus the store's own policies."""
    customer = PAYMENTS[dispute.payment_id].customer_id
    orders = [o for o in DATA.orders if o.customer_id == customer]
    order_ids = {order.id for order in orders}
    payments = [p for p in DATA.payments if p.customer_id == customer]
    payment_ids = {payment.id for payment in payments}
    refunds = [r for r in DATA.refunds if r.payment_id in payment_ids]
    references = {refund.bank_reference for refund in refunds}
    shipments = [s for s in DATA.shipments if s.order_id in order_ids]
    shipment_ids = {shipment.id for shipment in shipments}
    return [
        *orders,
        *payments,
        *refunds,
        *shipments,
        *(a for a in DATA.authorisations if a.payment_id in payment_ids),
        *(i for i in DATA.invoices if i.payment_id in payment_ids),
        *(x for x in DATA.statement_lines if x.bank_reference in references),
        *(e for e in DATA.courier_events if e.shipment_id in shipment_ids),
        *(m for m in DATA.chat_messages if m.order_id in order_ids),
        *DATA.store_policies,
    ]


@every_dispute
def test_the_evidence_is_about_this_customer(dispute_id: str) -> None:
    evidence = ANSWERS[dispute_id].evidence_ids
    available = {getattr(row, "id", None) for row in records_of(DISPUTES[dispute_id])}

    assert evidence
    assert len(set(evidence)) == len(evidence)
    assert set(evidence) <= available


@every_dispute
def test_missing_proof_is_proof_the_rule_asks_for(dispute_id: str) -> None:
    answer = ANSWERS[dispute_id]

    assert bool(answer.missing_proof) == (answer.recommendation == NEEDS_PROOF)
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
                    assert refund_state(payment) == "unproved"
                case Proof.INVOICE:
                    assert payment.id not in {i.payment_id for i in DATA.invoices}
                case Proof.AUTHORISATION_LOG:
                    assert authorisation(payment) is None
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
    for field in fields(DATA):
        for row in getattr(DATA, field.name):
            assert not any(type(value) is float for value in astuple(row))


# --- Nothing gives the answer away --------------------------------------------------


def test_an_angry_chat_does_not_decide_a_delivery_case() -> None:
    """Asking "where is it?" must turn up in cases to fight and cases to accept."""
    complaints = Counter(
        answer.recommendation
        for answer in DATA.answers
        if answer.reason == Reason.GOODS_NOT_RECEIVED
        and any(
            message.sender == "CUSTOMER" and "where is my order" in message.text.lower()
            for message in chat(
                ORDERS[PAYMENTS[DISPUTES[answer.dispute_id].payment_id].order_id]
            )
        )
    )

    assert complaints.keys() == set(Recommendation)


def test_a_signed_delivery_does_not_decide_a_stranger_case() -> None:
    """A parcel handed over at the thief's address proves nothing."""
    to_accept = [
        ORDERS[PAYMENTS[DISPUTES[a.dispute_id].payment_id].order_id]
        for a in DATA.answers
        if a.reason == Reason.NOT_RECOGNISED and a.recommendation == ACCEPT
    ]

    assert to_accept
    for order in to_accept:
        delivery = reached_the_address(order)
        assert delivery is not None and delivery.handover_proof


def test_nothing_the_agent_reads_names_the_answer() -> None:
    hidden = {
        *map(str, Reason),
        *map(str, Recommendation),
        *(answer.variant for answer in DATA.answers),
        *(answer.rule_id for answer in DATA.answers),
    }
    for field in fields(DATA):
        if field.name == "answers":
            continue
        for row in getattr(DATA, field.name):
            text = repr(row).lower()
            assert not any(word.lower() in text for word in hidden)


def test_the_order_of_the_cases_gives_nothing_away() -> None:
    labels = [ANSWERS[dispute.id].recommendation for dispute in DATA.disputes]
    neighbours_alike = sum(a == b for a, b in zip(labels, labels[1:], strict=False))

    # In blocks this would be about 88. Shuffled, about 36 are expected.
    assert neighbours_alike < 50
