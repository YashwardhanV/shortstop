"""Which records belong to a dispute, which proof they hold, and what they settle."""

from datetime import timedelta

import pytest
from dispute_worlds import file_for, new_start, play
from readings import CUSTOMER, STORE

from oppslab.casefile import CaseFile
from oppslab.proof import find_proof, missing_proof
from oppslab.records import Message, Payment, Policy
from oppslab.rulebook import Choice, Proof, Reason, load_rulebook
from oppslab.rules import recommend, speaks_against
from oppslab.testdata.generator import BATCHES
from oppslab.testdata.recipes import (
    Recipe,
    bare_scan_and_a_denial,
    extra_charge_given_back,
    handed_over_with_proof,
    last_scan_is_the_van,
    left_at_wrong_pincode,
    log_not_found,
    one_order_two_charges,
    refund_never_sent,
    refund_not_on_the_statement,
    refund_on_the_statement,
    second_invoice_not_found,
    statement_disagrees,
    two_real_orders,
    usual_phone_usual_home,
)
from oppslab.testdata.world import World

DELIVERY = Reason.GOODS_NOT_RECEIVED
REFUND = Reason.REFUND_NOT_PROCESSED
TWICE = Reason.CHARGED_TWICE
STRANGER = Reason.NOT_RECOGNISED


def missing(file: CaseFile) -> set[Proof]:
    dispute = file.dispute
    rule = load_rulebook().pick(
        dispute.network, dispute.gateway_code, dispute.created_at
    )
    return set(missing_proof(file, rule))


# --- Which records count ------------------------------------------------------------


def test_chats_and_parcels_are_about_the_disputed_order_only() -> None:
    file, outcome = play(handed_over_with_proof, DELIVERY)

    assert {scan.order_id for scan in file.scans} == {outcome.payment.order_id}
    assert {m.order_id for m in file.chat} <= {outcome.payment.order_id}
    # Money needs the customer's other payments beside it.
    assert len(file.payments) == 3
    assert all(record.id in file.records for record in file.payments)


def test_records_come_in_the_order_they_happened() -> None:
    file, _ = play(bare_scan_and_a_denial, DELIVERY)

    for records in (file.scans, file.chat, file.payments):
        times = [record.happened_at for record in records]
        assert times == sorted(times)


# --- What is missing ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("recipe", "reason", "expected"),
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
    recipe: Recipe, reason: Reason, expected: set[Proof]
) -> None:
    file, _ = play(recipe, reason)
    if reason == DELIVERY and not file.chat:
        # Whether the customer wrote in is chance, and not what this test is about.
        expected = expected | {Proof.CUSTOMER_CHAT}

    assert missing(file) == expected


def test_proof_that_was_found_is_named_by_its_record() -> None:
    file, _ = play(refund_on_the_statement, REFUND)

    refund = find_proof(file, REFUND, Proof.REFUND_RECORD)
    line = find_proof(file, REFUND, Proof.BANK_STATEMENT)

    assert [r.id for r in refund] == [file.refunds[0].id]
    assert [r.id for r in line] == [file.bank_lines[0].id]


def test_one_earlier_payment_is_not_enough() -> None:
    world = World(seed=7)
    start = new_start(world, "RuPay")
    first = min(world.of(Payment), key=lambda payment: payment.happened_at)
    # The later of the two moves to after the disputed purchase.
    for payment in world.of(Payment):
        if payment is not first:
            payment.happened_at = start.placed_at + timedelta(days=3)
    bought = world.buy(start.shopper, start.placed_at, "RuPay")
    world.deliver(bought.order)

    file = file_for(world, bought.payment, STRANGER)

    assert Proof.PAST_PAYMENTS in missing(file)


def test_a_policy_that_started_later_does_not_count() -> None:
    world = World(seed=7)
    start = new_start(world)
    bought = world.buy(start.shopper, start.placed_at, "UPI")
    world.deliver(bought.order)
    for policy in world.of(Policy):
        policy.happened_at = start.placed_at + timedelta(days=1)

    file = file_for(world, bought.payment, DELIVERY)

    assert Proof.STORE_POLICY in missing(file)


# --- What the records settle on their own -------------------------------------------

EVERY_KIND = [
    pytest.param(batch.recipe, reason, id=batch.recipe.__name__)
    for reason, batches in BATCHES.items()
    for batch in batches
]


@pytest.mark.parametrize(("recipe", "reason"), EVERY_KIND)
def test_the_rules_fight_exactly_when_nothing_speaks_against_it(
    recipe: Recipe, reason: Reason
) -> None:
    """Two functions say the same thing in two ways, so they have to agree."""
    file, _ = play(recipe, reason, network="RuPay")

    answer = recommend(file, reason)

    fights = answer is not None and answer.choice == Choice.FIGHT
    assert fights == (speaks_against(file, reason) is None)
    if answer:
        assert answer.evidence_ids
        assert set(answer.evidence_ids) <= file.records.keys()


# --- Who said it --------------------------------------------------------------------


def test_a_message_is_the_words_of_whoever_sent_it() -> None:
    file, _ = play(bare_scan_and_a_denial, DELIVERY)

    for message in file.chat:
        side = file.side_of(message.id)
        assert message.text in (CUSTOMER if side == "customer" else STORE)
    assert file.side_of(file.scans[-1].id) == "shop"  # The courier works for it.
    assert file.side_of(file.payment.id) is None
    assert file.side_of("msg_invented") is None


def test_a_message_about_another_order_counts_for_nobody() -> None:
    world = World(seed=7)
    start = new_start(world)
    earlier = world.order_of(world.of(Payment)[0])
    stray = world.say(earlier, 7, "CUSTOMER", "I have it, thank you.")
    bought = world.buy(start.shopper, start.placed_at, "UPI")
    world.deliver(bought.order)

    file = file_for(world, bought.payment, DELIVERY)

    assert isinstance(stray, Message)
    assert file.side_of(stray.id) is None
    assert stray.id not in file.records
