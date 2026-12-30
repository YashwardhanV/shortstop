"""The steps before anyone decides: the deadline, the rule and the missing proof."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import Session
from worlds import RAISED_AT, file_for, new_start, play

from oppslab.casefile import CaseFile
from oppslab.prepare import Prepared, Stopped, prepare
from oppslab.rulebook import Proof, Reason
from oppslab.testdata.generator import (
    Recipe,
    World,
    bare_scan_and_a_denial,
    extra_charge_given_back,
    handed_over_with_proof,
    last_scan_is_the_van,
    left_at_wrong_pincode,
    log_not_found,
    one_order_two_charges,
    refund_bounced,
    refund_never_sent,
    refund_not_on_the_statement,
    refund_on_the_statement,
    second_invoice_not_found,
    statement_disagrees,
    two_real_orders,
    usual_phone_usual_home,
)

DELIVERY = Reason.GOODS_NOT_RECEIVED
REFUND = Reason.REFUND_NOT_PROCESSED
TWICE = Reason.CHARGED_TWICE
STRANGER = Reason.NOT_RECOGNISED


def prepared(file: CaseFile, now: datetime = RAISED_AT) -> Prepared:
    result = prepare(file, now)
    assert isinstance(result, Prepared)
    return result


def stopped(file: CaseFile, now: datetime = RAISED_AT) -> str:
    result = prepare(file, now)
    assert isinstance(result, Stopped)
    return result.why


@pytest.fixture
def file(session: Session) -> CaseFile:
    return play(session, handed_over_with_proof, DELIVERY)


# --- The deadline -------------------------------------------------------------------


def test_one_second_before_the_deadline_there_is_still_time(file: CaseFile) -> None:
    last_moment = file.dispute.respond_by - timedelta(seconds=1)

    assert prepared(file, last_moment).time_left == timedelta(seconds=1)


def test_at_the_deadline_it_is_too_late(file: CaseFile) -> None:
    assert "deadline passed" in stopped(file, file.dispute.respond_by)


def test_a_time_without_a_zone_is_refused(file: CaseFile) -> None:
    with pytest.raises(ValueError, match="time zone"):
        prepare(file, datetime(2026, 12, 3))


@pytest.mark.parametrize("status", ["under_review", "won", "lost", "closed"])
def test_only_an_open_dispute_can_be_answered(file: CaseFile, status: str) -> None:
    file.dispute.status = status

    assert status in stopped(file)


# --- The rule -----------------------------------------------------------------------


def test_the_rule_comes_from_the_code_and_the_day(file: CaseFile) -> None:
    assert prepared(file).rule.id == "upi-1064"
    assert prepared(file).rulebook_version == "1"


def test_a_code_without_a_rule_goes_to_a_person(file: CaseFile) -> None:
    file.dispute.gateway_code = "1084"  # Retired before this dispute was raised.

    assert "UPI 1084 ended on 2026-11-24" in stopped(file)


def test_a_dispute_without_a_code_goes_to_a_person(file: CaseFile) -> None:
    """Razorpay's list can leave the network and its code out."""
    file.dispute.gateway_code = None

    assert "no network code" in stopped(file)


# --- What is missing ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("recipe", "reason", "missing"),
    [
        (handed_over_with_proof, DELIVERY, set()),
        (last_scan_is_the_van, DELIVERY, {Proof.DELIVERY_PROOF}),
        (bare_scan_and_a_denial, DELIVERY, {Proof.DELIVERY_PROOF}),
        # Signed for, but in another pincode.
        (left_at_wrong_pincode, DELIVERY, {Proof.DELIVERY_PROOF}),
        (refund_on_the_statement, REFUND, set()),
        (refund_not_on_the_statement, REFUND, {Proof.BANK_STATEMENT}),
        (statement_disagrees, REFUND, {Proof.BANK_STATEMENT}),
        (refund_never_sent, REFUND, {Proof.REFUND_RECORD, Proof.BANK_STATEMENT}),
        (refund_bounced, REFUND, {Proof.REFUND_RECORD, Proof.BANK_STATEMENT}),
        # The UPI rule for a double charge also asks for a refund record.
        (two_real_orders, TWICE, {Proof.REFUND_RECORD}),
        (second_invoice_not_found, TWICE, {Proof.INVOICE, Proof.REFUND_RECORD}),
        # Two charges, but only one invoice.
        (one_order_two_charges, TWICE, {Proof.INVOICE, Proof.REFUND_RECORD}),
        (extra_charge_given_back, TWICE, {Proof.INVOICE}),
        (usual_phone_usual_home, STRANGER, set()),
        (log_not_found, STRANGER, {Proof.AUTHORISATION_LOG}),
    ],
)
def test_says_what_is_missing(
    session: Session, recipe: Recipe, reason: Reason, missing: set[Proof]
) -> None:
    file = play(session, recipe, reason)
    if reason == DELIVERY:
        # Whether the customer wrote in is chance, and not what this test is about.
        missing = missing | ({Proof.CUSTOMER_CHAT} if not file.chat else set())
    if reason == REFUND:
        assert file.chat

    assert set(prepared(file).missing) == missing


def test_proof_that_was_found_is_named_by_its_record(session: Session) -> None:
    file = play(session, refund_on_the_statement, REFUND)

    found = prepared(file).found

    assert found[Proof.REFUND_RECORD] == (file.refunds[0].id,)
    assert found[Proof.BANK_STATEMENT] == (file.statement_lines[0].id,)
    assert {ref for refs in found.values() for ref in refs} <= file.records.keys()


def test_a_card_dispute_needs_two_earlier_payments(session: Session) -> None:
    file = play(session, usual_phone_usual_home, STRANGER, network="RuPay")
    assert len(prepared(file).found[Proof.PAST_PAYMENTS]) == 2


def test_one_earlier_payment_is_not_enough(session: Session) -> None:
    world = World(seed=7)
    start = new_start(world, "RuPay")
    first = min(world.payments, key=lambda payment: payment.created_at)
    # The later of the two moves to after the disputed purchase.
    for payment in world.payments:
        if payment is not first:
            payment.created_at = start.placed_at + timedelta(days=3)
    bought = world.buy(start.shopper, start.placed_at, "RuPay")
    world.deliver(bought.order)

    file = file_for(session, world, bought.payment, STRANGER)

    assert Proof.PAST_PAYMENTS in prepared(file).missing


def test_a_policy_that_started_later_does_not_count(session: Session) -> None:
    world = World(seed=7)
    start = new_start(world)
    bought = world.buy(start.shopper, start.placed_at, "UPI")
    world.deliver(bought.order)
    for policy in (world.refund_policy, world.delivery_policy):
        policy.valid_from = (start.placed_at + timedelta(days=1)).date()

    file = file_for(session, world, bought.payment, DELIVERY)

    assert Proof.STORE_POLICY in prepared(file).missing
