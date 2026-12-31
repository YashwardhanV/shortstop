"""The invented shop: its customers, and the ways to add records about them."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from random import Random
from string import ascii_letters, digits

from oppslab.models import (
    Authorisation,
    ChatMessage,
    CourierEvent,
    Customer,
    CustomerOrder,
    Invoice,
    Payment,
    Recommendation,
    Refund,
    Shipment,
    StatementLine,
    StorePolicy,
)
from oppslab.rulebook import IST, Proof
from oppslab.testdata import words

CUSTOMERS = 120
STORE_PINCODE = "560001"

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
        self,
        order: CustomerOrder,
        *,
        proof: bool = True,
        pincode: str | None = None,
        notes: tuple[str, ...] = words.DELIVERED_NOTES,
    ) -> CourierEvent:
        shipment, _ = self.send_out(order)
        return self._scan(
            shipment,
            "DELIVERED",
            pincode or order.pincode,
            self.on(order.placed_at, 5),
            self.rng.choice(notes),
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
            self.say(order, 2, "CUSTOMER", words.WHERE_IS_IT)
            self.say(order, 3, "STORE", words.CHECKING)

    def small_talk(self, order: CustomerOrder, *, store_only: bool) -> None:
        """Messages that decide nothing, so the one that does has to be found.

        Where the question is who placed the order, only the store writes. A customer
        asking for an evening delivery would be a clue that it was them.
        """
        if store_only:
            for text in self.rng.sample(words.UPDATES, self.rng.randint(1, 3)):
                self.say(order, self.rng.randint(1, 26), "STORE", text)
            return
        if self.rng.randrange(2) == 0:
            self.say(order, 1, "CUSTOMER", words.WHERE_I_LIVE)
            self.say(order, 2, "STORE", words.ADDED_A_NOTE)
        for question, reply in self.rng.sample(words.QUESTIONS, self.rng.randint(1, 3)):
            day = self.rng.randint(1, 25)
            self.say(order, day, "CUSTOMER", question)
            self.say(order, day + 1, "STORE", reply)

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
