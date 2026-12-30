"""The stories. Each one plays out a dispute and says what the right answer is."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta

from oppslab.models import (
    Authorisation,
    ChatMessage,
    CourierEvent,
    CustomerOrder,
    Payment,
    Recommendation,
)
from oppslab.rulebook import Proof
from oppslab.testdata import words
from oppslab.testdata.world import Outcome, Purchase, Start, World

FIGHT, ACCEPT, NEEDS_PROOF = Recommendation


# --- Recipes: "it never arrived" ----------------------------------------------------


def handed_over_with_proof(world: World, start: Start) -> Outcome:
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    delivery = world.deliver(bought.order)
    return Outcome(
        bought.payment, FIGHT, [delivery.id, bought.order.id, world.delivery_policy.id]
    )


def customer_said_it_came(world: World, start: Start) -> Outcome:
    """The courier has no code or signature, but the customer's own words do."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    delivery = world.deliver(bought.order, proof=False)
    message = world.say(bought.order, 6, "CUSTOMER", words.IT_CAME)
    return Outcome(bought.payment, FIGHT, [delivery.id, message.id, bought.order.id])


def complained_then_found_it(world: World, start: Start) -> Outcome:
    """The complaint is real, but so is the later message that takes it back."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    delivery = world.deliver(bought.order, proof=False)
    world.say(bought.order, 6, "CUSTOMER", words.NEVER_SAW_IT)
    world.say(bought.order, 7, "STORE", words.CHECKING)
    found = world.say(bought.order, 9, "CUSTOMER", words.FOUND_IT)
    return Outcome(bought.payment, FIGHT, [delivery.id, found.id, bought.order.id])


def scans_stop_but_it_came(world: World, start: Start) -> Outcome:
    """The courier never scanned the delivery. The customer is using the item."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    _, out = world.send_out(bought.order)
    message = world.say(bought.order, 10, "CUSTOMER", words.LIKES_IT)
    return Outcome(bought.payment, FIGHT, [out.id, message.id, bought.order.id])


def store_says_scan_was_wrong(world: World, start: Start) -> Outcome:
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    delivery = world.deliver(bought.order, proof=False)
    world.say(bought.order, 6, "CUSTOMER", words.NEVER_SAW_IT)
    world.say(bought.order, 7, "STORE", words.CHECKING)
    admission = world.say(bought.order, 10, "STORE", words.SCAN_WAS_WRONG)
    return Outcome(bought.payment, ACCEPT, [delivery.id, admission.id])


def note_contradicts_the_scan(world: World, start: Start) -> Outcome:
    """Scanned as signed for, but the agent's own note says he signed it himself."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    delivery = world.deliver(bought.order, notes=words.NOT_REALLY_DELIVERED)
    denial = world.say(bought.order, 6, "CUSTOMER", words.NEVER_SAW_IT)
    return Outcome(bought.payment, ACCEPT, [delivery.id, denial.id])


def parcel_lost(world: World, start: Start) -> Outcome:
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    event = world.end_badly(bought.order, "LOST", "Parcel cannot be found")
    return Outcome(bought.payment, ACCEPT, [event.id, bought.order.id])


def left_at_wrong_pincode(world: World, start: Start) -> Outcome:
    """Signed for, but somewhere else."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    nearby = str(int(bought.order.pincode) + world.rng.randint(1, 9))
    delivery = world.deliver(bought.order, pincode=nearby)
    return Outcome(bought.payment, ACCEPT, [delivery.id, bought.order.id])


def last_scan_is_the_van(world: World, start: Start) -> Outcome:
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    _, out = world.send_out(bought.order)
    return Outcome(
        bought.payment,
        NEEDS_PROOF,
        [out.id, bought.order.id],
        [Proof.DELIVERY_PROOF],
    )


def bare_scan_and_a_denial(world: World, start: Start) -> Outcome:
    """The courier says yes, the customer says no, and nothing settles it."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    delivery = world.deliver(bought.order, proof=False)
    message = world.say(bought.order, 6, "CUSTOMER", words.NEVER_SAW_IT)
    return Outcome(
        bought.payment,
        NEEDS_PROOF,
        [delivery.id, message.id],
        [Proof.DELIVERY_PROOF],
    )


def guard_took_some_parcel(world: World, start: Start) -> Outcome:
    """Somebody took a parcel. Nobody can say it was this one."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    delivery = world.deliver(bought.order, proof=False)
    message = world.say(bought.order, 6, "CUSTOMER", words.GUARD_TOOK_SOMETHING)
    world.say(bought.order, 7, "STORE", words.CHECKING)
    return Outcome(
        bought.payment,
        NEEDS_PROOF,
        [delivery.id, message.id],
        [Proof.DELIVERY_PROOF],
    )


# --- Recipes: "I never got my refund" -----------------------------------------------


@dataclass(frozen=True)
class Return:
    bought: Purchase
    arrival: CourierEvent
    promise: ChatMessage


def returned_in_time(world: World, start: Start, *, waiting: bool = True) -> Return:
    """The item is back in the warehouse, so the full amount is owed."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.deliver(bought.order)
    world.say(bought.order, 7, "CUSTOMER", words.WANTS_RETURN)
    arrival = world.take_back(bought.order)
    promise = world.say(bought.order, 13, "STORE", words.GOT_RETURN)
    if waiting:
        world.say(bought.order, 22, "CUSTOMER", words.STILL_WAITING)
    return Return(bought, arrival, promise)


def refund_on_the_statement(world: World, start: Start) -> Outcome:
    back = returned_in_time(world, start)
    refund = world.refund(back.bought.payment, day=14)
    line = world.bank_line(refund)
    return Outcome(back.bought.payment, FIGHT, [refund.id, line.id])


def asked_after_the_window(world: World, start: Start) -> Outcome:
    """No refund is owed, because the customer asked too late."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    delivery = world.deliver(bought.order)
    day = world.rng.randint(15, 20)
    request = world.say(bought.order, day, "CUSTOMER", words.WANTS_RETURN)
    world.say(bought.order, day + 1, "STORE", words.TOO_LATE)
    return Outcome(
        bought.payment, FIGHT, [delivery.id, request.id, world.refund_policy.id]
    )


def took_store_credit(world: World, start: Start) -> Outcome:
    """The refund was owed, until the customer swapped it for credit and spent it."""
    back = returned_in_time(world, start, waiting=False)
    order = back.bought.order
    request = world.say(order, 15, "CUSTOMER", words.CREDIT_PLEASE)
    reply = world.say(order, 16, "STORE", words.CREDIT_ADDED)
    thanks = world.say(order, 18, "CUSTOMER", words.CREDIT_USED)
    return Outcome(back.bought.payment, FIGHT, [request.id, reply.id, thanks.id])


def decided_to_keep_it(world: World, start: Start) -> Outcome:
    bought = world.buy(start.shopper, start.placed_at, start.network)
    delivery = world.deliver(bought.order)
    world.say(bought.order, 7, "CUSTOMER", words.WANTS_RETURN)
    world.say(bought.order, 8, "STORE", words.HOW_TO_RETURN)
    message = world.say(bought.order, 9, "CUSTOMER", words.KEEPS_IT)
    return Outcome(bought.payment, FIGHT, [delivery.id, message.id])


def promised_without_a_return(world: World, start: Start) -> Outcome:
    """No parcel came back, because the store said it need not."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.deliver(bought.order)
    broken = world.say(bought.order, 6, "CUSTOMER", words.CAME_BROKEN)
    promise = world.say(bought.order, 8, "STORE", words.NO_NEED_TO_SEND_BACK)
    world.say(bought.order, 22, "CUSTOMER", words.STILL_WAITING)
    return Outcome(bought.payment, ACCEPT, [broken.id, promise.id])


def late_but_the_store_agreed(world: World, start: Start) -> Outcome:
    """The policy says no, and then the store says yes."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.deliver(bought.order)
    world.say(bought.order, 15, "CUSTOMER", words.WANTS_RETURN)
    world.say(bought.order, 16, "STORE", words.TOO_LATE)
    world.say(bought.order, 17, "CUSTOMER", words.WAS_AWAY)
    promise = world.say(bought.order, 19, "STORE", words.MADE_AN_EXCEPTION)
    world.say(bought.order, 26, "CUSTOMER", words.STILL_WAITING)
    return Outcome(bought.payment, ACCEPT, [promise.id])


def refund_never_sent(world: World, start: Start) -> Outcome:
    back = returned_in_time(world, start)
    return Outcome(back.bought.payment, ACCEPT, [back.arrival.id, back.promise.id])


def refund_too_small(world: World, start: Start) -> Outcome:
    """A real refund that reached the bank, but not for the amount owed."""
    back = returned_in_time(world, start)
    owed = back.bought.payment.amount_paise
    part = owed * world.rng.randint(40, 80) // 100
    refund = world.refund(back.bought.payment, day=14, amount=part)
    line = world.bank_line(refund)
    return Outcome(back.bought.payment, ACCEPT, [back.arrival.id, refund.id, line.id])


def refund_not_on_the_statement(world: World, start: Start) -> Outcome:
    back = returned_in_time(world, start)
    refund = world.refund(back.bought.payment, day=14)
    return Outcome(
        back.bought.payment,
        NEEDS_PROOF,
        [back.arrival.id, refund.id],
        [Proof.BANK_STATEMENT],
    )


def statement_disagrees(world: World, start: Start) -> Outcome:
    """The gateway and the bank show different amounts for one refund."""
    back = returned_in_time(world, start)
    refund = world.refund(back.bought.payment, day=14)
    line = world.bank_line(refund, amount=refund.amount_paise // 10)
    return Outcome(
        back.bought.payment,
        NEEDS_PROOF,
        [back.arrival.id, refund.id, line.id],
        [Proof.BANK_STATEMENT],
    )


def refund_sent_another_way(world: World, start: Start) -> Outcome:
    """The store says it paid, but nothing on file shows it."""
    back = returned_in_time(world, start)
    claim = world.say(back.bought.order, 24, "STORE", words.SENT_FROM_THE_BANK)
    return Outcome(
        back.bought.payment,
        NEEDS_PROOF,
        [back.arrival.id, claim.id],
        [Proof.REFUND_RECORD, Proof.BANK_STATEMENT],
    )


# --- Recipes: "I was charged twice" -------------------------------------------------


def charged_again(world: World, start: Start) -> tuple[Purchase, Payment]:
    """One order and one invoice, but two captured payments."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    extra = world.pay(bought.order, start.network, wait=world.rng.randint(60, 600))
    world.log(extra, device_id=start.shopper.device_id, city=start.shopper.city)
    world.deliver(bought.order)
    world.say(bought.order, 6, "CUSTOMER", words.CHARGED_AGAIN)
    return bought, extra


def second_order(
    world: World, start: Start, *, shipped: bool = True
) -> tuple[Purchase, Payment, Authorisation]:
    """The same item ordered again from the same phone, a few minutes later."""
    first = world.buy(start.shopper, start.placed_at, start.network)
    later = start.placed_at + timedelta(minutes=world.rng.randint(5, 50))
    order = world.order(start.shopper, later, like=first.order)
    payment = world.pay(order, start.network)
    log = world.log(payment, device_id=start.shopper.device_id, city=start.shopper.city)
    world.deliver(first.order)
    if shipped:
        world.deliver(order)
        world.say(order, 6, "CUSTOMER", words.CHARGED_AGAIN)
    return first, payment, log


def two_real_orders(world: World, start: Start) -> Outcome:
    first, payment, log = second_order(world, start)
    invoice = world.invoice(payment)
    return Outcome(payment, FIGHT, [first.invoice.id, invoice.id, first.log.id, log.id])


def extra_charge_given_back(world: World, start: Start) -> Outcome:
    bought, extra = charged_again(world, start)
    refund = world.refund(extra, day=8)
    line = world.bank_line(refund)
    return Outcome(extra, FIGHT, [bought.payment.id, extra.id, refund.id, line.id])


def wanted_two_pieces(world: World, start: Start) -> Outcome:
    """One order, but the customer asked for a second piece and paid for it."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    extra = world.pay(bought.order, start.network, wait=world.rng.randint(60, 600))
    world.log(extra, device_id=start.shopper.device_id, city=start.shopper.city)
    invoice = world.invoice(extra)
    request = world.say(bought.order, 1, "CUSTOMER", words.WANTS_TWO)
    reply = world.say(bought.order, 2, "STORE", words.ADDED_THE_SECOND)
    world.deliver(bought.order)
    world.say(bought.order, 20, "CUSTOMER", words.CHARGED_AGAIN)
    return Outcome(extra, FIGHT, [bought.invoice.id, invoice.id, request.id, reply.id])


def admitted_the_second_order(world: World, start: Start) -> Outcome:
    """An invoice is missing, but the customer has said that both orders are theirs."""
    first, payment, log = second_order(world, start)
    order = next(order for order in world.orders if order.id == payment.order_id)
    message = world.say(order, 8, "CUSTOMER", words.BOTH_ARE_OURS)
    return Outcome(payment, FIGHT, [first.log.id, log.id, message.id])


def app_ordered_again(world: World, start: Start) -> Outcome:
    """Two orders, two invoices, two logs, and the store knows only one was real."""
    first, payment, _ = second_order(world, start, shipped=False)
    world.invoice(payment)
    order = next(order for order in world.orders if order.id == payment.order_id)
    world.say(order, 3, "CUSTOMER", words.CHARGED_AGAIN)
    admission = world.say(order, 5, "STORE", words.APP_ORDERED_AGAIN)
    return Outcome(payment, ACCEPT, [first.payment.id, payment.id, admission.id])


def cancelled_the_second(world: World, start: Start) -> Outcome:
    _, payment, _ = second_order(world, start, shipped=False)
    world.invoice(payment)
    order = next(order for order in world.orders if order.id == payment.order_id)
    request = world.say(order, 1, "CUSTOMER", words.CANCEL_THE_SECOND)
    reply = world.say(order, 2, "STORE", words.CANCELLED)
    world.say(order, 20, "CUSTOMER", words.STILL_WAITING)
    return Outcome(payment, ACCEPT, [payment.id, request.id, reply.id])


def one_order_two_charges(world: World, start: Start) -> Outcome:
    bought, extra = charged_again(world, start)
    return Outcome(extra, ACCEPT, [bought.payment.id, extra.id, bought.invoice.id])


def extra_charge_refund_bounced(world: World, start: Start) -> Outcome:
    bought, extra = charged_again(world, start)
    refund = world.refund(extra, day=8, failed=True)
    return Outcome(
        extra, ACCEPT, [bought.payment.id, extra.id, bought.invoice.id, refund.id]
    )


def second_invoice_not_found(world: World, start: Start) -> Outcome:
    first, payment, log = second_order(world, start)
    return Outcome(
        payment,
        NEEDS_PROOF,
        [first.invoice.id, first.log.id, log.id, payment.order_id],
        [Proof.INVOICE],
    )


def invoice_was_for_someone_else(world: World, start: Start) -> Outcome:
    """There is an invoice, and the store has said that it is the wrong one."""
    first, payment, log = second_order(world, start)
    wrong = world.invoice(payment)
    order = next(order for order in world.orders if order.id == payment.order_id)
    message = world.say(order, 8, "STORE", words.INVOICE_IS_NOT_YOURS)
    return Outcome(
        payment,
        NEEDS_PROOF,
        [first.invoice.id, wrong.id, message.id, log.id],
        [Proof.INVOICE],
    )


# --- Recipes: "that wasn't me" ------------------------------------------------------


def usual_phone_usual_home(world: World, start: Start) -> Outcome:
    bought = world.buy(start.shopper, start.placed_at, start.network)
    delivery = world.deliver(bought.order)
    past = [log.id for log in start.shopper.earlier_logs]
    return Outcome(
        bought.payment, FIGHT, [bought.log.id, *past, bought.invoice.id, delivery.id]
    )


def buyer_wrote_to_the_store(world: World, start: Start) -> Outcome:
    """Nobody asks for the warranty on a parcel they never ordered."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    delivery = world.deliver(bought.order, proof=False)
    message = world.say(bought.order, 10, "CUSTOMER", words.LIKES_IT)
    past = [log.id for log in start.shopper.earlier_logs]
    return Outcome(
        bought.payment, FIGHT, [bought.log.id, *past, delivery.id, message.id]
    )


def explained_the_new_phone(world: World, start: Start) -> Outcome:
    bought = world.buy(start.shopper, start.placed_at, start.network)
    bought.log.device_id = world.new_id("device")
    message = world.say(bought.order, 1, "CUSTOMER", words.NEW_PHONE)
    delivery = world.deliver(bought.order)
    return Outcome(
        bought.payment,
        FIGHT,
        [bought.log.id, message.id, delivery.id, bought.order.id],
    )


def sent_as_a_gift(world: World, start: Start) -> Outcome:
    """The usual phone, but a new address, which the customer explained."""
    _, address, pincode = world.new_home(not_in=start.shopper.city)
    order = world.order(start.shopper, start.placed_at, home=(address, pincode))
    payment = world.pay(order, start.network)
    log = world.log(payment, device_id=start.shopper.device_id, city=start.shopper.city)
    world.invoice(payment)
    message = world.say(order, 1, "CUSTOMER", words.ITS_A_GIFT)
    delivery = world.deliver(order)
    past = [log.id for log in start.shopper.earlier_logs]
    return Outcome(payment, FIGHT, [log.id, *past, message.id, delivery.id])


def bought_by_a_stranger(
    world: World,
    start: Start,
    *,
    device_id: str | None = None,
    factor: str | None = None,
    result: str = "APPROVED",
) -> tuple[CustomerOrder, Outcome]:
    """Bought in another city, with a parcel signed for at a new address."""
    city, address, pincode = world.new_home(not_in=start.shopper.city)
    order = world.order(start.shopper, start.placed_at, home=(address, pincode))
    payment = world.pay(order, start.network)
    log = world.log(
        payment,
        device_id=device_id or world.new_id("device"),
        city=city,
        factor=factor,
        result=result,
    )
    world.invoice(payment)
    world.deliver(order)
    past = [log.id for log in start.shopper.earlier_logs]
    return order, Outcome(payment, ACCEPT, [log.id, *past, order.id])


def no_second_factor(world: World, start: Start) -> Outcome:
    return bought_by_a_stranger(world, start, factor="NONE")[1]


def declined_but_charged(world: World, start: Start) -> Outcome:
    return bought_by_a_stranger(world, start, result="DECLINED")[1]


def phone_was_stolen(world: World, start: Start) -> Outcome:
    """The usual phone in a thief's hand. The owner wrote in the next day."""
    order, outcome = bought_by_a_stranger(
        world, start, device_id=start.shopper.device_id
    )
    message = world.say(order, 1, "CUSTOMER", words.PHONE_STOLEN)
    return replace(outcome, evidence=[*outcome.evidence, message.id])


def account_was_taken_over(world: World, start: Start) -> Outcome:
    """The thief explains the new phone just as a real customer would."""
    order, outcome = bought_by_a_stranger(world, start)
    world.say(order, 1, "CUSTOMER", words.NEW_PHONE)
    finding = world.say(order, 12, "STORE", words.ACCOUNT_TAKEN)
    return replace(outcome, evidence=[*outcome.evidence, finding.id])


def log_was_for_another_order(world: World, start: Start) -> Outcome:
    bought = world.buy(start.shopper, start.placed_at, start.network)
    delivery = world.deliver(bought.order)
    message = world.say(bought.order, 12, "STORE", words.LOG_IS_NOT_YOURS)
    return Outcome(
        bought.payment,
        NEEDS_PROOF,
        [bought.log.id, message.id, bought.invoice.id, delivery.id],
        [Proof.AUTHORISATION_LOG],
    )


def log_not_found(world: World, start: Start) -> Outcome:
    order = world.order(start.shopper, start.placed_at)
    payment = world.pay(order, start.network)
    invoice = world.invoice(payment)
    delivery = world.deliver(order)
    return Outcome(
        payment, NEEDS_PROOF, [invoice.id, delivery.id], [Proof.AUTHORISATION_LOG]
    )


Recipe = Callable[[World, Start], Outcome]
