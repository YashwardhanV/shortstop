"""The invented shop: its customers, and the ways to add records about them."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from random import Random
from string import ascii_letters, digits
from typing import Literal

from oppslab.records import (
    Authorisation,
    BankLine,
    Customer,
    Invoice,
    Message,
    Order,
    Payment,
    Policy,
    Record,
    Refund,
    Scan,
)
from oppslab.rulebook import IST, Choice, Proof
from oppslab.testdata import words

type Factor = Literal["UPI_PIN", "OTP", "NONE"]
type Result = Literal["APPROVED", "DECLINED"]
type Sender = Literal["CUSTOMER", "SHOP"]
type Status = Literal[
    "PICKED_UP",
    "IN_TRANSIT",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "LOST",
    "RETURNED_TO_SENDER",
]

CUSTOMERS = 120
SHOP_PINCODE = "560001"
# The day the shop opened its books.
OPENED = datetime(2026, 1, 1, tzinfo=IST)

NETWORKS = ("UPI", "UPI", "UPI", "RuPay", "Visa")
CARDS = ("RuPay", "Visa")
HANDOVER: tuple[Literal["OTP"], Literal["SIGNATURE"]] = ("OTP", "SIGNATURE")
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
class Parcel:
    """What stays the same on every scan of one parcel."""

    id: str
    order: Order
    direction: Literal["TO_CUSTOMER", "RETURN"]
    courier: str
    tracking_number: str


@dataclass(frozen=True)
class Outcome:
    """What a recipe leaves behind: the disputed payment and the right answer."""

    payment: Payment
    choice: Choice
    evidence: list[str]
    missing: list[Proof] = field(default_factory=list)


class World:
    """The records made so far, and the ways to add more."""

    def __init__(self, seed: int) -> None:
        self.rng = Random(seed)
        self.used_ids: set[str] = set()
        self.records: list[Record] = []
        self.refund_policy = self._policy(
            title="Returns and refunds",
            text=(
                "You can ask to return an item within 7 days of delivery. We refund "
                "the full amount once the item is back at our warehouse."
            ),
        )
        self.delivery_policy = self._policy(
            title="Delivery",
            text=(
                "We deliver to the address on the order. The courier asks for a "
                "one-time code or a signature when handing over the parcel."
            ),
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

    def add[R: Record](self, record: R) -> R:
        self.records.append(record)
        return record

    def of[R: Record](self, shape: type[R]) -> list[R]:
        return [record for record in self.records if isinstance(record, shape)]

    def order_of(self, payment: Payment) -> Order:
        return next(o for o in self.of(Order) if o.id == payment.order_id)

    def _policy(self, title: str, text: str) -> Policy:
        return self.add(
            Policy(
                id=self.new_id("policy"),
                customer_id=None,
                happened_at=OPENED,
                title=title,
                text=text,
            )
        )

    def _new_shopper(self) -> Shopper:
        name = f"{self.rng.choice(FIRST_NAMES)} {self.rng.choice(LAST_NAMES)}"
        city, address, pincode = self.new_home()
        customer_id = self.new_id("cust")
        customer = Customer(
            id=customer_id, customer_id=customer_id, happened_at=OPENED, name=name
        )
        return Shopper(
            record=self.add(customer),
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
        like: Order | None = None,
    ) -> Order:
        address, pincode = home or (shopper.address, shopper.pincode)
        item, price = (like.item, like.amount_paise) if like else self.rng.choice(ITEMS)
        return self.add(
            Order(
                id=self.new_id("order"),
                customer_id=shopper.record.id,
                happened_at=placed_at,
                item=item,
                amount_paise=price,
                address=address,
                pincode=pincode,
            )
        )

    def pay(self, order: Order, network: str, wait: int = 0) -> Payment:
        """A captured payment, `wait` seconds after it would normally follow."""
        return self.add(
            Payment(
                id=self.new_id("pay"),
                customer_id=order.customer_id,
                happened_at=order.happened_at + timedelta(seconds=60 + wait),
                order_id=order.id,
                amount_paise=order.amount_paise,
                status="captured",
                network=network,
            )
        )

    def log(
        self,
        payment: Payment,
        *,
        device_id: str,
        city: str,
        factor: Factor | None = None,
        result: Result = "APPROVED",
    ) -> Authorisation:
        usual: Factor = "UPI_PIN" if payment.network == "UPI" else "OTP"
        log_id, seconds = self.new_id("auth"), self.rng.randint(5, 40)
        return self.add(
            Authorisation(
                id=log_id,
                customer_id=payment.customer_id,
                happened_at=payment.happened_at - timedelta(seconds=seconds),
                payment_id=payment.id,
                factor=factor or usual,
                result=result,
                device_id=device_id,
                city=city,
            )
        )

    def invoice(self, payment: Payment) -> Invoice:
        return self.add(
            Invoice(
                id=self.new_id("inv"),
                customer_id=payment.customer_id,
                happened_at=payment.happened_at + timedelta(seconds=30),
                order_id=payment.order_id,
                payment_id=payment.id,
                amount_paise=payment.amount_paise,
            )
        )

    def buy(self, shopper: Shopper, placed_at: datetime, network: str) -> "Purchase":
        """An ordinary purchase from the customer's own phone to their own home."""
        order = self.order(shopper, placed_at)
        payment = self.pay(order, network)
        log = self.log(payment, device_id=shopper.device_id, city=shopper.city)
        return Purchase(order, payment, log, self.invoice(payment))

    # --- Moving parcels ---

    def ship(
        self, order: Order, *, day: int, back: bool = False
    ) -> tuple[Parcel, Scan]:
        """A parcel handed to a courier, that many days after the order."""
        picked_up_at = self.on(order.happened_at, day)
        parcel = Parcel(
            id=self.new_id("ship"),
            order=order,
            direction="RETURN" if back else "TO_CUSTOMER",
            courier=self.rng.choice(COURIERS),
            tracking_number=str(self.rng.randrange(10**11, 10**12)),
        )
        origin = order.pincode if back else SHOP_PINCODE
        return parcel, self.scan(
            parcel, "PICKED_UP", origin, picked_up_at, "Parcel collected"
        )

    def scan(
        self,
        parcel: Parcel,
        status: Status,
        pincode: str,
        at: datetime,
        note: str,
        handover_proof: Literal["OTP", "SIGNATURE"] | None = None,
    ) -> Scan:
        return self.add(
            Scan(
                id=self.new_id("scan"),
                customer_id=parcel.order.customer_id,
                happened_at=at,
                parcel_id=parcel.id,
                order_id=parcel.order.id,
                direction=parcel.direction,
                courier=parcel.courier,
                tracking_number=parcel.tracking_number,
                status=status,
                pincode=pincode,
                handover_proof=handover_proof,
                note=note,
            )
        )

    def send_out(self, order: Order) -> tuple[Parcel, Scan]:
        """To the customer's city, and onto the delivery van on day 4."""
        parcel, _ = self.ship(order, day=1)
        self.scan(
            parcel,
            "IN_TRANSIT",
            order.pincode,
            self.on(order.happened_at, 3),
            "Reached the delivery centre",
        )
        out = self.scan(
            parcel,
            "OUT_FOR_DELIVERY",
            order.pincode,
            self.on(order.happened_at, 4),
            "With the delivery agent",
        )
        return parcel, out

    def deliver(
        self,
        order: Order,
        *,
        proof: bool = True,
        pincode: str | None = None,
        notes: tuple[str, ...] = words.DELIVERED_NOTES,
    ) -> Scan:
        parcel, _ = self.send_out(order)
        return self.scan(
            parcel,
            "DELIVERED",
            pincode or order.pincode,
            self.on(order.happened_at, 5),
            self.rng.choice(notes),
            self.rng.choice(HANDOVER) if proof else None,
        )

    def end_badly(self, order: Order, status: Status, note: str) -> Scan:
        parcel, _ = self.send_out(order)
        pincode = SHOP_PINCODE if status == "RETURNED_TO_SENDER" else order.pincode
        return self.scan(parcel, status, pincode, self.on(order.happened_at, 9), note)

    def take_back(self, order: Order) -> Scan:
        """The customer sends the item back in time, and it arrives on day 12."""
        parcel, _ = self.ship(order, day=9, back=True)
        return self.scan(
            parcel,
            "DELIVERED",
            SHOP_PINCODE,
            self.on(order.happened_at, 12),
            "Delivered",
            "SIGNATURE",
        )

    # --- Talking and refunding ---

    def say(
        self, order: Order, day: int, sender: Sender, texts: str | tuple[str, ...]
    ) -> Message:
        message_id = self.new_id("msg")
        text = texts if isinstance(texts, str) else self.rng.choice(texts)
        return self.add(
            Message(
                id=message_id,
                customer_id=order.customer_id,
                happened_at=self.on(order.happened_at, day),
                order_id=order.id,
                sender=sender,
                text=text,
            )
        )

    def maybe_ask_where_it_is(self, order: Order) -> None:
        if self.rng.randrange(3) > 0:
            self.say(order, 2, "CUSTOMER", words.WHERE_IS_IT)
            self.say(order, 3, "SHOP", words.CHECKING)

    def small_talk(self, order: Order, *, shop_only: bool) -> None:
        """Messages that decide nothing, so the one that does has to be found.

        Where the question is who placed the order, only the shop writes. A customer
        asking for an evening delivery would be a clue that it was them.
        """
        if shop_only:
            for text in self.rng.sample(words.UPDATES, self.rng.randint(1, 3)):
                self.say(order, self.rng.randint(1, 26), "SHOP", text)
            return
        if self.rng.randrange(2) == 0:
            self.say(order, 1, "CUSTOMER", words.WHERE_I_LIVE)
            self.say(order, 2, "SHOP", words.ADDED_A_NOTE)
        for question, reply in self.rng.sample(words.QUESTIONS, self.rng.randint(1, 3)):
            day = self.rng.randint(1, 25)
            self.say(order, day, "CUSTOMER", question)
            self.say(order, day + 1, "SHOP", reply)

    def refund(
        self,
        payment: Payment,
        *,
        day: int,
        amount: int | None = None,
        failed: bool = False,
    ) -> Refund:
        refund_id = self.new_id("rfnd")
        reference = None if failed else str(self.rng.randrange(10**11, 10**12))
        return self.add(
            Refund(
                id=refund_id,
                customer_id=payment.customer_id,
                happened_at=self.on(payment.happened_at, day),
                payment_id=payment.id,
                amount_paise=amount or payment.amount_paise,
                status="failed" if failed else "processed",
                bank_reference=reference,
            )
        )

    def bank_line(self, refund: Refund, amount: int | None = None) -> BankLine:
        """The refund as the shop's own bank shows it, a day later."""
        assert refund.bank_reference is not None
        next_day = refund.happened_at.astimezone(IST).date() + timedelta(days=1)
        return self.add(
            BankLine(
                id=self.new_id("stmt"),
                customer_id=refund.customer_id,
                happened_at=datetime.combine(next_day, time(), tzinfo=IST),
                bank_reference=refund.bank_reference,
                amount_paise=amount or refund.amount_paise,
                description="REFUND TO CUSTOMER",
            )
        )


@dataclass(frozen=True)
class Purchase:
    order: Order
    payment: Payment
    log: Authorisation
    invoice: Invoice


@dataclass(frozen=True)
class Start:
    """Who is buying, when, and how they pay."""

    shopper: Shopper
    placed_at: datetime
    network: str
