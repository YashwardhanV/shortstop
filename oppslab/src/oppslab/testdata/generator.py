"""Invents 100 payment disputes whose right answer is already known.

Each recipe below plays out one case the way it would really happen: an order is paid
for, invoiced and shipped, and then something goes wrong, or the customer only says it
did. What the recipe does decides the answer. The tests then judge every case again
from the records alone, so an answer can't quietly disagree with them.

The people, addresses and orders are all made up.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from operator import attrgetter
from random import Random
from string import ascii_letters, digits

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
    Recommendation,
    Refund,
    Shipment,
    StatementLine,
    StorePolicy,
)
from oppslab.rulebook import IST, Proof, Reason, Rule, load_rulebook

SEED = 20261230
CUSTOMERS = 120
STORE_PINCODE = "560001"

# Disputes are raised in this window. It has NPCI's change of 25 November inside it.
FIRST_DISPUTE = date(2026, 10, 1)
LAST_DISPUTE = date(2026, 12, 24)
# Every customer's two earlier orders are finished before the first disputed one.
FIRST_EARLIER_ORDER = date(2026, 6, 1)
EARLIER_ORDER_DAYS = 70

NETWORKS = ("UPI", "UPI", "UPI", "RuPay", "Visa")
CARDS = ("RuPay", "Visa")
COURIERS = ("SwiftKart Express", "BharatParcel", "TezShip")

FIRST_NAMES = (
    "Aarav Aditi Ananya Arjun Bhavna Chetan Deepa Farhan Gauri Harish Isha Jatin "
    "Kavya Lakshmi Manoj Meera Nikhil Pooja Rahul Ritu Sana Suresh Tanvi Vikram"
).split()
LAST_NAMES = (
    "Agarwal Bose Chauhan Das Gupta Iyer Jain Khan Kulkarni Mishra Nair Patel "
    "Rao Reddy Saxena Sharma Singh Thomas"
).split()
STREETS = ("MG Road", "Station Road", "Nehru Nagar", "Gandhi Chowk", "Lake View Road")
CITIES = {
    "Indore": 452001,
    "Pune": 411001,
    "Jaipur": 302001,
    "Lucknow": 226001,
    "Kochi": 682001,
    "Nagpur": 440001,
    "Surat": 395001,
    "Patna": 800001,
    "Chennai": 600001,
}
# Name and price in paise.
ITEMS = (
    ("Steel water bottle", 59_900),
    ("Cotton bedsheet set", 129_900),
    ("Running shoes", 249_900),
    ("Bluetooth earphones", 179_900),
    ("Pressure cooker, 5 litre", 219_500),
    ("Study lamp", 89_900),
    ("Smart watch", 499_900),
    ("Trolley bag", 389_900),
    ("Mixer grinder", 344_950),
    ("Office chair", 799_900),
    ("Silk saree", 1_249_900),
    ("Air fryer", 649_900),
)

WHERE_IS_IT = (
    "Where is my order? The app has shown the same thing for two days.",
    "Where is my order? I needed it this week. This is very poor service.",
    "Mera order kahan hai? Itna time kyun lag raha hai?",
)
CHECKING = (
    "Sorry for the wait. I am checking with the courier.",
    "Thank you for writing in. I have asked the courier for an update.",
)
IT_CAME = (
    "Parcel mil gaya, thank you.",
    "It reached me this evening. The box was a little dented but the item is fine.",
)
NEVER_SAW_IT = (
    "Tracking says delivered but nobody came to my house. I do not have the parcel.",
    "Delivered dikha raha hai par mujhe kuch nahi mila.",
)
WANTS_RETURN = (
    "I want to return this. It does not suit me. Please refund me.",
    "Mujhe yeh wapas karna hai. Refund kab milega?",
)
GOT_RETURN = "Your return has reached our warehouse. We will refund the full amount."
TOO_LATE = "Sorry, returns close 7 days after delivery, so we cannot take this back."
STILL_WAITING = (
    "I still do not see the refund in my account. How long will it take?",
    "Refund abhi tak nahi aaya. Please check.",
)
CHARGED_AGAIN = (
    "My account shows two payments of the same amount. Why?",
    "Do baar paise kat gaye. Please check.",
)
LIKES_IT = (
    "I have been using it every day. Can you send me the GST invoice?",
    "I am using it and it works well. How do I register the warranty?",
)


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
class Shopper:
    """A customer with their usual phone and home."""

    record: Customer
    device_id: str
    city: str
    address: str
    pincode: str
    earlier_logs: list[Authorisation] = field(default_factory=list)


@dataclass(frozen=True)
class Outcome:
    """What a recipe leaves behind: the disputed payment and the right answer."""

    payment: Payment
    recommendation: Recommendation
    evidence: list[str]
    missing: list[Proof] = field(default_factory=list)


class World:
    """The records made so far, and the ways to add more."""

    def __init__(self, seed: int) -> None:
        self.rng = Random(seed)
        self.used_ids: set[str] = set()
        self.orders: list[CustomerOrder] = []
        self.payments: list[Payment] = []
        self.authorisations: list[Authorisation] = []
        self.invoices: list[Invoice] = []
        self.refunds: list[Refund] = []
        self.statement_lines: list[StatementLine] = []
        self.shipments: list[Shipment] = []
        self.courier_events: list[CourierEvent] = []
        self.chat_messages: list[ChatMessage] = []
        self.refund_policy = StorePolicy(
            id=self.new_id("policy"),
            title="Returns and refunds",
            text=(
                "You can ask to return an item within 7 days of delivery. We refund "
                "the full amount once the item is back at our warehouse."
            ),
            valid_from=date(2026, 1, 1),
        )
        self.delivery_policy = StorePolicy(
            id=self.new_id("policy"),
            title="Delivery",
            text=(
                "We deliver to the address on the order. The courier asks for a "
                "one-time code or a signature when handing over the parcel."
            ),
            valid_from=date(2026, 1, 1),
        )
        self.shoppers = [self._new_shopper() for _ in range(CUSTOMERS)]

    def new_id(self, prefix: str) -> str:
        """An ID shaped like Razorpay's: a prefix and 14 letters or digits."""
        while True:
            suffix = "".join(self.rng.choices(ascii_letters + digits, k=14))
            new = f"{prefix}_{suffix}"
            if new not in self.used_ids:
                self.used_ids.add(new)
                return new

    def _new_shopper(self) -> Shopper:
        name = f"{self.rng.choice(FIRST_NAMES)} {self.rng.choice(LAST_NAMES)}"
        city, address, pincode = self.new_home()
        return Shopper(
            record=Customer(id=self.new_id("cust"), name=name),
            device_id=self.new_id("device"),
            city=city,
            address=address,
            pincode=pincode,
        )

    def new_home(self, not_in: str | None = None) -> tuple[str, str, str]:
        city = self.rng.choice([city for city in CITIES if city != not_in])
        pincode = str(CITIES[city] + self.rng.randrange(20))
        street = self.rng.choice(STREETS)
        return city, f"{self.rng.randint(1, 220)}, {street}, {city}", pincode

    def on(self, start: datetime, days: int) -> datetime:
        """Some time between 9:00 and 20:00 in India, that many days after `start`."""
        day = start.astimezone(IST).date() + timedelta(days=days)
        seconds = self.rng.randrange(9 * 3600, 20 * 3600)
        midnight = datetime.combine(day, time(), tzinfo=IST)
        return (midnight + timedelta(seconds=seconds)).astimezone(UTC)

    # --- Buying ---

    def order(
        self,
        shopper: Shopper,
        placed_at: datetime,
        *,
        home: tuple[str, str] | None = None,
        like: CustomerOrder | None = None,
    ) -> CustomerOrder:
        address, pincode = home or (shopper.address, shopper.pincode)
        item, price = (like.item, like.amount_paise) if like else self.rng.choice(ITEMS)
        order = CustomerOrder(
            id=self.new_id("order"),
            customer_id=shopper.record.id,
            item=item,
            amount_paise=price,
            address=address,
            pincode=pincode,
            placed_at=placed_at,
        )
        self.orders.append(order)
        return order

    def pay(self, order: CustomerOrder, network: str, wait: int = 0) -> Payment:
        """A captured payment, `wait` seconds after it would normally follow."""
        payment = Payment(
            id=self.new_id("pay"),
            order_id=order.id,
            customer_id=order.customer_id,
            amount_paise=order.amount_paise,
            status="captured",
            network=network,
            created_at=order.placed_at + timedelta(seconds=60 + wait),
        )
        self.payments.append(payment)
        return payment

    def log(
        self,
        payment: Payment,
        *,
        device_id: str,
        city: str,
        factor: str | None = None,
        result: str = "APPROVED",
    ) -> Authorisation:
        usual = "UPI_PIN" if payment.network == "UPI" else "OTP"
        log = Authorisation(
            id=self.new_id("auth"),
            payment_id=payment.id,
            factor=factor or usual,
            result=result,
            device_id=device_id,
            city=city,
            created_at=payment.created_at - timedelta(seconds=self.rng.randint(5, 40)),
        )
        self.authorisations.append(log)
        return log

    def invoice(self, payment: Payment) -> Invoice:
        invoice = Invoice(
            id=self.new_id("inv"),
            order_id=payment.order_id,
            payment_id=payment.id,
            amount_paise=payment.amount_paise,
            issued_at=payment.created_at + timedelta(seconds=30),
        )
        self.invoices.append(invoice)
        return invoice

    def buy(self, shopper: Shopper, placed_at: datetime, network: str) -> "Purchase":
        """An ordinary purchase from the customer's own phone to their own home."""
        order = self.order(shopper, placed_at)
        payment = self.pay(order, network)
        log = self.log(payment, device_id=shopper.device_id, city=shopper.city)
        return Purchase(order, payment, log, self.invoice(payment))

    # --- Moving parcels ---

    def ship(
        self, order: CustomerOrder, *, day: int, back: bool = False
    ) -> tuple[Shipment, CourierEvent]:
        """A parcel handed to a courier, that many days after the order."""
        picked_up_at = self.on(order.placed_at, day)
        shipment = Shipment(
            id=self.new_id("ship"),
            order_id=order.id,
            direction="RETURN" if back else "TO_CUSTOMER",
            courier=self.rng.choice(COURIERS),
            tracking_number=str(self.rng.randrange(10**11, 10**12)),
            created_at=picked_up_at - timedelta(hours=1),
        )
        self.shipments.append(shipment)
        origin = order.pincode if back else STORE_PINCODE
        return shipment, self._scan(
            shipment, "PICKED_UP", origin, picked_up_at, "Parcel collected"
        )

    def _scan(
        self,
        shipment: Shipment,
        status: str,
        pincode: str,
        at: datetime,
        note: str,
        handover_proof: str | None = None,
    ) -> CourierEvent:
        event = CourierEvent(
            id=self.new_id("scan"),
            shipment_id=shipment.id,
            status=status,
            pincode=pincode,
            handover_proof=handover_proof,
            note=note,
            created_at=at,
        )
        self.courier_events.append(event)
        return event

    def send_out(self, order: CustomerOrder) -> tuple[Shipment, CourierEvent]:
        """To the customer's city, and onto the delivery van on day 4."""
        shipment, _ = self.ship(order, day=1)
        self._scan(
            shipment,
            "IN_TRANSIT",
            order.pincode,
            self.on(order.placed_at, 3),
            "Reached the delivery centre",
        )
        out = self._scan(
            shipment,
            "OUT_FOR_DELIVERY",
            order.pincode,
            self.on(order.placed_at, 4),
            "With the delivery agent",
        )
        return shipment, out

    def deliver(
        self, order: CustomerOrder, *, proof: bool = True, pincode: str | None = None
    ) -> CourierEvent:
        shipment, _ = self.send_out(order)
        return self._scan(
            shipment,
            "DELIVERED",
            pincode or order.pincode,
            self.on(order.placed_at, 5),
            "Delivered",
            self.rng.choice(["OTP", "SIGNATURE"]) if proof else None,
        )

    def end_badly(self, order: CustomerOrder, status: str, note: str) -> CourierEvent:
        shipment, _ = self.send_out(order)
        pincode = STORE_PINCODE if status == "RETURNED_TO_SENDER" else order.pincode
        return self._scan(shipment, status, pincode, self.on(order.placed_at, 9), note)

    def take_back(self, order: CustomerOrder) -> CourierEvent:
        """The customer sends the item back in time, and it arrives on day 12."""
        shipment, _ = self.ship(order, day=9, back=True)
        return self._scan(
            shipment,
            "DELIVERED",
            STORE_PINCODE,
            self.on(order.placed_at, 12),
            "Delivered",
            "SIGNATURE",
        )

    # --- Talking and refunding ---

    def say(
        self, order: CustomerOrder, day: int, sender: str, texts: str | tuple[str, ...]
    ) -> ChatMessage:
        message = ChatMessage(
            id=self.new_id("msg"),
            order_id=order.id,
            sender=sender,
            text=texts if isinstance(texts, str) else self.rng.choice(texts),
            created_at=self.on(order.placed_at, day),
        )
        self.chat_messages.append(message)
        return message

    def maybe_ask_where_it_is(self, order: CustomerOrder) -> None:
        if self.rng.randrange(3) > 0:
            self.say(order, 2, "CUSTOMER", WHERE_IS_IT)
            self.say(order, 3, "STORE", CHECKING)

    def refund(
        self,
        payment: Payment,
        *,
        day: int,
        amount: int | None = None,
        failed: bool = False,
    ) -> Refund:
        refund = Refund(
            id=self.new_id("rfnd"),
            payment_id=payment.id,
            amount_paise=amount or payment.amount_paise,
            status="failed" if failed else "processed",
            bank_reference=(
                None if failed else str(self.rng.randrange(10**11, 10**12))
            ),
            created_at=self.on(payment.created_at, day),
        )
        self.refunds.append(refund)
        return refund

    def bank_line(self, refund: Refund, amount: int | None = None) -> StatementLine:
        """The refund as the store's own bank shows it, a day later."""
        assert refund.bank_reference is not None
        line = StatementLine(
            id=self.new_id("stmt"),
            bank_reference=refund.bank_reference,
            amount_paise=amount or refund.amount_paise,
            description="REFUND TO CUSTOMER",
            posted_on=refund.created_at.astimezone(IST).date() + timedelta(days=1),
        )
        self.statement_lines.append(line)
        return line


@dataclass(frozen=True)
class Purchase:
    order: CustomerOrder
    payment: Payment
    log: Authorisation
    invoice: Invoice


@dataclass(frozen=True)
class Start:
    """Who is buying, when, and how they pay."""

    shopper: Shopper
    placed_at: datetime
    network: str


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
    message = world.say(bought.order, 6, "CUSTOMER", IT_CAME)
    return Outcome(bought.payment, FIGHT, [delivery.id, message.id, bought.order.id])


def parcel_lost(world: World, start: Start) -> Outcome:
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    event = world.end_badly(bought.order, "LOST", "Parcel cannot be found")
    return Outcome(bought.payment, ACCEPT, [event.id, bought.order.id])


def parcel_came_back(world: World, start: Start) -> Outcome:
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.maybe_ask_where_it_is(bought.order)
    event = world.end_badly(
        bought.order, "RETURNED_TO_SENDER", "Address not found, sent back"
    )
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
    message = world.say(bought.order, 6, "CUSTOMER", NEVER_SAW_IT)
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


def returned_in_time(world: World, start: Start) -> Return:
    """The item is back in the warehouse, so the full amount is owed."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    world.deliver(bought.order)
    world.say(bought.order, 7, "CUSTOMER", WANTS_RETURN)
    arrival = world.take_back(bought.order)
    promise = world.say(bought.order, 13, "STORE", GOT_RETURN)
    world.say(bought.order, 22, "CUSTOMER", STILL_WAITING)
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
    request = world.say(bought.order, day, "CUSTOMER", WANTS_RETURN)
    world.say(bought.order, day + 1, "STORE", TOO_LATE)
    return Outcome(
        bought.payment, FIGHT, [delivery.id, request.id, world.refund_policy.id]
    )


def refund_never_sent(world: World, start: Start) -> Outcome:
    back = returned_in_time(world, start)
    return Outcome(back.bought.payment, ACCEPT, [back.arrival.id, back.promise.id])


def refund_bounced(world: World, start: Start) -> Outcome:
    back = returned_in_time(world, start)
    refund = world.refund(back.bought.payment, day=14, failed=True)
    return Outcome(back.bought.payment, ACCEPT, [back.arrival.id, refund.id])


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


# --- Recipes: "I was charged twice" -------------------------------------------------


def charged_again(world: World, start: Start) -> tuple[Purchase, Payment]:
    """One order and one invoice, but two captured payments."""
    bought = world.buy(start.shopper, start.placed_at, start.network)
    extra = world.pay(bought.order, start.network, wait=world.rng.randint(60, 600))
    world.log(extra, device_id=start.shopper.device_id, city=start.shopper.city)
    world.deliver(bought.order)
    world.say(bought.order, 6, "CUSTOMER", CHARGED_AGAIN)
    return bought, extra


def second_order(world: World, start: Start) -> tuple[Purchase, Payment, Authorisation]:
    """The same item bought twice on purpose, a few minutes apart."""
    first = world.buy(start.shopper, start.placed_at, start.network)
    later = start.placed_at + timedelta(minutes=world.rng.randint(5, 50))
    order = world.order(start.shopper, later, like=first.order)
    payment = world.pay(order, start.network)
    log = world.log(payment, device_id=start.shopper.device_id, city=start.shopper.city)
    world.deliver(first.order)
    world.deliver(order)
    world.say(order, 6, "CUSTOMER", CHARGED_AGAIN)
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
    message = world.say(bought.order, 10, "CUSTOMER", LIKES_IT)
    past = [log.id for log in start.shopper.earlier_logs]
    return Outcome(
        bought.payment, FIGHT, [bought.log.id, *past, delivery.id, message.id]
    )


def bought_by_a_stranger(
    world: World, start: Start, *, factor: str | None = None, result: str = "APPROVED"
) -> Outcome:
    """A new phone in another city, and a parcel signed for at a new address."""
    city, address, pincode = world.new_home(not_in=start.shopper.city)
    order = world.order(start.shopper, start.placed_at, home=(address, pincode))
    payment = world.pay(order, start.network)
    log = world.log(
        payment,
        device_id=world.new_id("device"),
        city=city,
        factor=factor,
        result=result,
    )
    world.invoice(payment)
    world.deliver(order)
    past = [log.id for log in start.shopper.earlier_logs]
    return Outcome(payment, ACCEPT, [log.id, *past, order.id])


def no_second_factor(world: World, start: Start) -> Outcome:
    return bought_by_a_stranger(world, start, factor="NONE")


def declined_but_charged(world: World, start: Start) -> Outcome:
    return bought_by_a_stranger(world, start, result="DECLINED")


def log_not_found(world: World, start: Start) -> Outcome:
    order = world.order(start.shopper, start.placed_at)
    payment = world.pay(order, start.network)
    invoice = world.invoice(payment)
    delivery = world.deliver(order)
    return Outcome(
        payment, NEEDS_PROOF, [invoice.id, delivery.id], [Proof.AUTHORISATION_LOG]
    )


Recipe = Callable[[World, Start], Outcome]


# --- The mix ------------------------------------------------------------------------


@dataclass(frozen=True)
class Batch:
    """How many cases to make with a recipe, and how many of those are practice."""

    recipe: Recipe
    cases: int
    practice: int
    networks: tuple[str, ...] = NETWORKS


BATCHES: dict[Reason, list[Batch]] = {
    Reason.GOODS_NOT_RECEIVED: [
        Batch(handed_over_with_proof, 6, 2),
        Batch(customer_said_it_came, 5, 1),
        Batch(parcel_lost, 3, 1),
        Batch(parcel_came_back, 3, 1),
        Batch(left_at_wrong_pincode, 3, 1),
        Batch(last_scan_is_the_van, 3, 1),
        Batch(bare_scan_and_a_denial, 2, 1),
    ],
    Reason.REFUND_NOT_PROCESSED: [
        Batch(refund_on_the_statement, 6, 2),
        Batch(asked_after_the_window, 5, 1),
        Batch(refund_never_sent, 3, 1),
        Batch(refund_bounced, 3, 1),
        Batch(refund_too_small, 3, 1),
        Batch(refund_not_on_the_statement, 3, 1),
        Batch(statement_disagrees, 2, 1),
    ],
    Reason.CHARGED_TWICE: [
        Batch(two_real_orders, 6, 2),
        Batch(extra_charge_given_back, 5, 2),
        Batch(one_order_two_charges, 5, 1),
        Batch(extra_charge_refund_bounced, 4, 1),
        Batch(second_invoice_not_found, 5, 1),
    ],
    Reason.NOT_RECOGNISED: [
        Batch(usual_phone_usual_home, 7, 2),
        Batch(buyer_wrote_to_the_store, 5, 2),
        # UPI always asks for a PIN, so only a card can be charged without a check.
        Batch(no_second_factor, 4, 1, CARDS),
        Batch(declined_but_charged, 4, 1),
        Batch(log_not_found, 5, 1),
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
            world.say(bought.order, 7, "CUSTOMER", WANTS_RETURN)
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
