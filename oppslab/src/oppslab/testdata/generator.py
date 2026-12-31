"""Invents 100 payment disputes whose right answer is already known.

Each recipe below plays out one case the way it would really happen: an order is paid
for, invoiced and shipped, and then something goes wrong, or the customer only says it
did. What the recipe does decides the answer. The tests then judge every case again
from the records alone, so an answer can't quietly disagree with them.

The people, addresses and orders are all made up.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from operator import attrgetter

from oppslab.models import (
    Authorisation,
    ChatMessage,
    CourierEvent,
    Customer,
    CustomerOrder,
    Dispute,
    DisputeAnswer,
    Invoice,
    Payment,
    Refund,
    Shipment,
    StatementLine,
    StorePolicy,
)
from oppslab.rulebook import IST, Reason, Rule, load_rulebook
from oppslab.testdata import recipes, words
from oppslab.testdata.world import CARDS, NETWORKS, Shopper, Start, World

SEED = 20261230

# Disputes are raised in this window. It has NPCI's change of 25 November inside it.
FIRST_DISPUTE = date(2026, 10, 1)
LAST_DISPUTE = date(2026, 12, 24)
# Every customer's two earlier orders are finished before the first disputed one.
FIRST_EARLIER_ORDER = date(2026, 6, 1)
EARLIER_ORDER_DAYS = 70


@dataclass(frozen=True)
class Dataset:
    customers: list[Customer]
    orders: list[CustomerOrder]
    payments: list[Payment]
    authorisations: list[Authorisation]
    invoices: list[Invoice]
    refunds: list[Refund]
    statement_lines: list[StatementLine]
    shipments: list[Shipment]
    courier_events: list[CourierEvent]
    chat_messages: list[ChatMessage]
    store_policies: list[StorePolicy]
    disputes: list[Dispute]
    answers: list[DisputeAnswer]


@dataclass(frozen=True)
class Batch:
    """How many cases to make with a recipe, and how many of those are practice."""

    recipe: recipes.Recipe
    cases: int
    practice: int
    networks: tuple[str, ...] = NETWORKS


# Practice shows one case of 30 kinds. The other 12 kinds are only in the locked set.
BATCHES: dict[Reason, list[Batch]] = {
    Reason.GOODS_NOT_RECEIVED: [
        Batch(recipes.handed_over_with_proof, 3, 1),
        Batch(recipes.customer_said_it_came, 3, 1),
        Batch(recipes.complained_then_found_it, 3, 1),
        Batch(recipes.scans_stop_but_it_came, 2, 0),
        Batch(recipes.parcel_lost, 2, 1),
        Batch(recipes.left_at_wrong_pincode, 2, 0),
        Batch(recipes.store_says_scan_was_wrong, 3, 1),
        Batch(recipes.note_contradicts_the_scan, 2, 1),
        Batch(recipes.last_scan_is_the_van, 1, 0),
        Batch(recipes.bare_scan_and_a_denial, 2, 1),
        Batch(recipes.guard_took_some_parcel, 2, 1),
    ],
    Reason.REFUND_NOT_PROCESSED: [
        Batch(recipes.refund_on_the_statement, 3, 1),
        Batch(recipes.asked_after_the_window, 3, 1),
        Batch(recipes.took_store_credit, 3, 1),
        Batch(recipes.decided_to_keep_it, 2, 0),
        Batch(recipes.refund_never_sent, 2, 1),
        Batch(recipes.refund_too_small, 2, 0),
        Batch(recipes.promised_without_a_return, 3, 1),
        Batch(recipes.late_but_the_store_agreed, 2, 1),
        Batch(recipes.refund_not_on_the_statement, 1, 0),
        Batch(recipes.statement_disagrees, 1, 0),
        Batch(recipes.refund_sent_another_way, 3, 1),
    ],
    Reason.CHARGED_TWICE: [
        Batch(recipes.two_real_orders, 3, 1),
        Batch(recipes.extra_charge_given_back, 3, 1),
        Batch(recipes.wanted_two_pieces, 3, 1),
        Batch(recipes.admitted_the_second_order, 2, 1),
        Batch(recipes.one_order_two_charges, 2, 1),
        Batch(recipes.extra_charge_refund_bounced, 2, 0),
        Batch(recipes.app_ordered_again, 3, 1),
        Batch(recipes.cancelled_the_second, 2, 0),
        Batch(recipes.second_invoice_not_found, 2, 1),
        Batch(recipes.invoice_was_for_someone_else, 3, 1),
    ],
    Reason.NOT_RECOGNISED: [
        Batch(recipes.usual_phone_usual_home, 4, 1),
        Batch(recipes.buyer_wrote_to_the_store, 3, 1),
        Batch(recipes.explained_the_new_phone, 3, 1),
        Batch(recipes.sent_as_a_gift, 2, 1),
        # UPI always asks for a PIN, so only a card can be charged without a check.
        Batch(recipes.no_second_factor, 2, 1, CARDS),
        Batch(recipes.declined_but_charged, 2, 0),
        Batch(recipes.phone_was_stolen, 2, 1),
        Batch(recipes.account_was_taken_over, 2, 0),
        Batch(recipes.log_not_found, 2, 0),
        Batch(recipes.log_was_for_another_order, 3, 1),
    ],
}


# --- Putting it together ------------------------------------------------------------


def generate(seed: int = SEED) -> Dataset:
    world = World(seed)
    for shopper in world.shoppers:
        add_earlier_orders(world, shopper)

    disputes: list[Dispute] = []
    answers: list[DisputeAnswer] = []
    # One case each, so that no customer's records mix two disputes.
    shoppers = iter(world.rng.sample(world.shoppers, len(world.shoppers)))
    for reason, batches in BATCHES.items():
        for batch in batches:
            for number in range(batch.cases):
                raised_at = pick_day(world)
                days_before = world.rng.randint(28, 35)
                start = Start(
                    shopper=next(shoppers),
                    placed_at=world.on(raised_at, -days_before),
                    network=world.rng.choice(batch.networks),
                )
                outcome = batch.recipe(world, start)
                disputed = next(
                    order
                    for order in world.orders
                    if order.id == outcome.payment.order_id
                )
                world.small_talk(disputed, store_only=reason == Reason.NOT_RECOGNISED)
                rule = rule_in_force(reason, start.network, raised_at)
                dispute = raise_dispute(world, outcome.payment, rule, raised_at)
                disputes.append(dispute)
                answers.append(
                    DisputeAnswer(
                        dispute_id=dispute.id,
                        split="practice" if number < batch.practice else "locked",
                        reason=reason,
                        recommendation=outcome.recommendation,
                        rule_id=rule.id,
                        variant=batch.recipe.__name__,
                        evidence_ids=outcome.evidence,
                        missing_proof=[str(proof) for proof in outcome.missing],
                    )
                )

    # IDs are random, so sorting by ID hides the order the cases were made in.
    by_id = attrgetter("id")
    return Dataset(
        customers=sorted((shopper.record for shopper in world.shoppers), key=by_id),
        orders=sorted(world.orders, key=by_id),
        payments=sorted(world.payments, key=by_id),
        authorisations=sorted(world.authorisations, key=by_id),
        invoices=sorted(world.invoices, key=by_id),
        refunds=sorted(world.refunds, key=by_id),
        statement_lines=sorted(world.statement_lines, key=by_id),
        shipments=sorted(world.shipments, key=by_id),
        courier_events=sorted(world.courier_events, key=by_id),
        chat_messages=sorted(world.chat_messages, key=by_id),
        store_policies=sorted([world.refund_policy, world.delivery_policy], key=by_id),
        disputes=sorted(disputes, key=by_id),
        answers=sorted(answers, key=attrgetter("dispute_id")),
    )


def add_earlier_orders(world: World, shopper: Shopper) -> None:
    """Two finished orders each, so there is a history and a search finds noise."""
    for _ in range(2):
        first_day = datetime.combine(FIRST_EARLIER_ORDER, time(), tzinfo=IST)
        placed_at = world.on(first_day, world.rng.randrange(EARLIER_ORDER_DAYS))
        bought = world.buy(shopper, placed_at, world.rng.choice(NETWORKS))
        shopper.earlier_logs.append(bought.log)
        world.maybe_ask_where_it_is(bought.order)
        world.deliver(bought.order, proof=world.rng.randrange(4) > 0)
        if world.rng.randrange(6) == 0:
            world.say(bought.order, 7, "CUSTOMER", words.WANTS_RETURN)
            world.take_back(bought.order)
            world.bank_line(world.refund(bought.payment, day=13))


def pick_day(world: World) -> datetime:
    midnight = datetime.combine(FIRST_DISPUTE, time(), tzinfo=IST)
    days = (LAST_DISPUTE - FIRST_DISPUTE).days
    return world.on(midnight, world.rng.randint(0, days))


def rule_in_force(reason: Reason, network: str, raised_at: datetime) -> Rule:
    """The first rule listed for this reason, network and day."""
    day = raised_at.astimezone(IST).date()
    return next(
        rule
        for rule in load_rulebook().rules
        if (rule.reason, rule.network) == (reason, network) and rule.covers(day)
    )


def raise_dispute(
    world: World, payment: Payment, rule: Rule, raised_at: datetime
) -> Dispute:
    return Dispute(
        id=world.new_id("disp"),
        payment_id=payment.id,
        amount_paise=payment.amount_paise,
        currency="INR",
        amount_deducted_paise=0,
        network=rule.network,
        gateway_code=rule.code,
        # Razorpay's own codes look like this: "Authorization Noncompliance" is
        # authorization_noncompliance. These ones are invented in the same way.
        reason_code="_".join(rule.title.lower().replace("/", " ").split()),
        reason_description=rule.title,
        status="open",
        phase="chargeback",
        created_at=raised_at,
        respond_by=raised_at + timedelta(days=world.rng.randint(7, 10)),
    )
