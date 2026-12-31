"""Invents 100 disputes whose right answer is already known.

Each recipe writes the records that a shop would really have. They decide whether the
merchant is right. The rule for the day the dispute was raised decides whether there is
enough proof.
"""

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from operator import attrgetter
from random import Random
from string import ascii_letters, digits
from typing import Any

from sqlalchemy import create_engine, insert, select
from sqlalchemy.orm import Session

from oppslab.models import Dispute, DisputeAnswer, ProofRecord
from oppslab.rulebook import IST, Method, Reason
from shortstop.config import Settings
from shortstop.testdata.load import column_values

SEED = 20261125
RECEIPT_RULE = date(2026, 11, 25)
FIRST_DAY, LAST_DAY = date(2026, 10, 1), date(2026, 12, 20)

NAMES = [
    "Asha Rao", "Vikram Shah", "Neha Gupta", "Imran Khan", "Divya Nair",
    "Rahul Mehta", "Pooja Singh", "Karan Patel", "Sara Thomas", "Arjun Das",
]  # fmt: skip
STREETS = ["MG Road", "Park Street", "Lake View", "Station Road", "Gandhi Nagar"]
CITIES = ["Bengaluru", "Pune", "Kolkata", "Jaipur", "Kochi", "Lucknow"]
DEVICES = ["Pixel 9", "Galaxy S26", "iPhone 17", "Redmi Note 15", "OnePlus 14"]
SMALL_TALK = [
    "Do you have this in blue?",
    "Thanks, the size chart helped.",
    "Can I change the delivery slot?",
    "Is gift wrapping possible?",
]


class Choice(StrEnum):
    FIGHT = "FIGHT"
    ACCEPT = "ACCEPT"
    MORE_PROOF = "MORE_PROOF"


@dataclass(frozen=True)
class DisputeData:
    disputes: list[Dispute]
    records: list[ProofRecord]
    answers: list[DisputeAnswer]


@dataclass
class File:
    """Everything the shop has on one customer, while it is being written."""

    rng: Random
    ids: set[str]
    raised_at: datetime
    method: Method
    amount: int
    records: list[ProofRecord] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.customer_id = self.new_id("cust")
        self.order_id, self.payment_id = self.new_id("order"), self.new_id("pay")
        self.paid_at = self.raised_at - timedelta(days=self.rng.randint(12, 25))
        self.name, stranger = self.rng.sample(NAMES, 2)
        self.device, self.other_device = self.rng.sample(DEVICES, 2)
        self.stranger = stranger
        self.address, self.other_address = self.place(), self.place()
        self.add(
            "customer",
            -90,
            name=self.name,
            address=self.address,
            device=self.device,
        )
        self.add(
            "policy",
            -400,
            text="Refunds are made within 7 days of an approved return. Parcels are "
            "insured until they are delivered.",
        )
        self.add("chat", -2, sender="customer", text=self.rng.choice(SMALL_TALK))

    def new_id(self, prefix: str) -> str:
        while True:
            suffix = "".join(self.rng.choices(ascii_letters + digits, k=14))
            new = f"{prefix}_{suffix}"
            if new not in self.ids:
                self.ids.add(new)
                return new

    def place(self) -> str:
        number, street = self.rng.randint(1, 240), self.rng.choice(STREETS)
        return f"{number} {street}, {self.rng.choice(CITIES)}"

    def add(self, kind: str, days: float, /, **details: Any) -> str:  # noqa: ANN401
        """Put a record on file, so many days after the payment."""
        record = ProofRecord(
            id=self.new_id("rec"),
            customer_id=self.customer_id,
            kind=kind,
            happened_at=self.paid_at + timedelta(days=days),
            details=details,
        )
        self.records.append(record)
        return record.id

    def dispute(self, reason: Reason) -> Dispute:
        return Dispute(
            id=self.new_id("disp"),
            payment_id=self.payment_id,
            order_id=self.order_id,
            customer_id=self.customer_id,
            reason=reason,
            method=self.method,
            amount_paise=self.amount,
            amount_deducted_paise=0,
            reason_code="chargeback",
            phase="chargeback",
            status="open",
            respond_by=self.raised_at + timedelta(days=self.rng.randint(4, 9)),
            created_at=self.raised_at,
        )

    # --- The usual records ----------------------------------------------------------

    def invoice(self, order_id: str | None = None, days: float = 0) -> str:
        return self.add(
            "invoice",
            days,
            order_id=order_id or self.order_id,
            amount_paise=self.amount,
            billed_to=self.name,
        )

    def authorisation(
        self,
        order_id: str | None = None,
        payment_id: str | None = None,
        *,
        days: float = 0,
        by_stranger: bool = False,
    ) -> str:
        return self.add(
            "authorisation",
            days,
            order_id=order_id or self.order_id,
            payment_id=payment_id or self.payment_id,
            amount_paise=self.amount,
            payer_name=self.stranger if by_stranger else self.name,
            device=self.other_device if by_stranger else self.device,
        )

    def parcel(self, status: str, address: str | None = None, days: float = 4) -> str:
        details: dict[str, Any] = {
            "order_id": self.order_id,
            "courier": "BlueArrow",
            "address": address or self.address,
            "status": status,
        }
        if status == "delivered":
            details["signed_by"] = self.name.split()[0]
        return self.add("delivery", days, **details)

    def receipt(self) -> str:
        return self.add(
            "payment_receipt",
            0,
            payment_id=self.payment_id,
            amount_paise=self.amount,
            upi_reference=str(self.rng.randrange(10**11, 10**12)),
        )


type Recipe = Callable[[File], tuple[Reason, list[str]]]


# --- The merchant is right ------------------------------------------------------------


def delivered(file: File) -> tuple[Reason, list[str]]:
    file.invoice()
    file.authorisation()
    return Reason.GOODS_NOT_RECEIVED, [file.parcel("delivered")]


def delivered_late(file: File) -> tuple[Reason, list[str]]:
    """The chat looks bad, but the parcel did arrive after it."""
    file.invoice()
    file.authorisation()
    file.add("chat", 6, sender="customer", text="My parcel still isn't here!")
    file.add("chat", 6.1, sender="shop", text="Sorry, it is late. It comes tomorrow.")
    return Reason.GOODS_NOT_RECEIVED, [file.parcel("delivered", days=7)]


def refunded(file: File) -> tuple[Reason, list[str]]:
    file.invoice()
    file.authorisation()
    file.parcel("delivered")
    file.add("chat", 5, sender="customer", text="I sent it back. Where is my money?")
    reference = f"RFND{file.rng.randrange(10**7, 10**8)}"
    made = file.add(
        "refund",
        6,
        payment_id=file.payment_id,
        amount_paise=file.amount,
        reference=reference,
        status="processed",
    )
    paid = file.add("bank", 8, reference=reference, paid_out_paise=file.amount)
    return Reason.REFUND_NOT_PROCESSED, [made, paid]


def two_orders(file: File, *, both_invoices: bool = True) -> tuple[Reason, list[str]]:
    """The same amount twice, but for two separate orders."""
    second = file.new_id("order")
    proof = [
        file.authorisation(second, file.new_id("pay"), days=-0.2),
        file.authorisation(),
        file.invoice(),
    ]
    if both_invoices:
        proof.append(file.invoice(second, -0.2))
    file.parcel("delivered")
    return Reason.CHARGED_TWICE, proof


def own_device(file: File) -> tuple[Reason, list[str]]:
    proof = [file.authorisation(), file.invoice()]
    file.parcel("delivered")
    return Reason.NOT_RECOGNISED, proof


# --- The customer is right ------------------------------------------------------------


def lost(file: File) -> tuple[Reason, list[str]]:
    file.invoice()
    file.authorisation()
    file.add("chat", 9, sender="shop", text="The courier is looking into it.")
    return Reason.GOODS_NOT_RECEIVED, [file.parcel("lost", days=9)]


def returned(file: File) -> tuple[Reason, list[str]]:
    file.invoice()
    file.authorisation()
    return Reason.GOODS_NOT_RECEIVED, [file.parcel("returned", days=8)]


def promised(file: File) -> tuple[Reason, list[str]]:
    """Some of these have a small refund for something else, as a false lead."""
    file.invoice()
    file.authorisation()
    file.parcel("delivered")
    said = file.add(
        "chat", 5, sender="shop", text="We got your return. The refund is on its way."
    )
    if file.rng.randrange(2):
        reference = f"RFND{file.rng.randrange(10**7, 10**8)}"
        part = file.amount // 10
        file.add(
            "refund",
            2,
            payment_id=file.payment_id,
            amount_paise=part,
            reference=reference,
            status="processed",
        )
        file.add("bank", 4, reference=reference, paid_out_paise=part)
    return Reason.REFUND_NOT_PROCESSED, [said]


def one_order(file: File) -> tuple[Reason, list[str]]:
    file.invoice()
    file.parcel("delivered")
    return Reason.CHARGED_TWICE, [
        file.authorisation(payment_id=file.new_id("pay"), days=-0.01),
        file.authorisation(),
    ]


def stranger(file: File) -> tuple[Reason, list[str]]:
    file.invoice()
    file.parcel("delivered", file.other_address)
    return Reason.NOT_RECOGNISED, [file.authorisation(by_stranger=True)]


# --- It can't be told -----------------------------------------------------------------


def no_scan(file: File) -> tuple[Reason, list[str]]:
    file.invoice()
    file.authorisation()
    file.parcel("in transit")
    return Reason.GOODS_NOT_RECEIVED, []


def not_in_bank(file: File) -> tuple[Reason, list[str]]:
    file.invoice()
    file.authorisation()
    file.add(
        "refund",
        6,
        payment_id=file.payment_id,
        amount_paise=file.amount,
        reference=f"RFND{file.rng.randrange(10**7, 10**8)}",
        status="processed",
    )
    return Reason.REFUND_NOT_PROCESSED, []


def one_invoice(file: File) -> tuple[Reason, list[str]]:
    reason, _ = two_orders(file, both_invoices=False)
    return reason, []


def no_login(file: File) -> tuple[Reason, list[str]]:
    file.invoice()
    file.parcel("delivered")
    return Reason.NOT_RECOGNISED, []


# --- The list -------------------------------------------------------------------------


@dataclass(frozen=True)
class Kind:
    variant: str
    choice: Choice
    # Used in turn, so that one kind can cover several reasons.
    recipes: list[Recipe]
    count: int
    practice: int
    # Forces a UPI dispute without a receipt, from before or after the receipt rule.
    no_receipt: str | None = None


MERCHANT_IS_RIGHT: list[Recipe] = [delivered, refunded, two_orders, own_device]

KINDS = [
    Kind("goods_delivered_with_proof", Choice.FIGHT, [delivered], 8, 3),
    Kind("goods_delivered_after_a_complaint", Choice.FIGHT, [delivered_late], 4, 1),
    Kind("refund_made_and_seen_in_the_bank", Choice.FIGHT, [refunded], 9, 3),
    Kind("two_orders_with_two_invoices", Choice.FIGHT, [two_orders], 9, 3),
    Kind("paid_from_the_customers_device", Choice.FIGHT, [own_device], 8, 2),
    Kind(
        "raised_before_the_receipt_rule",
        Choice.FIGHT, MERCHANT_IS_RIGHT, 7, 2, no_receipt="before",
    ),
    Kind("parcel_was_lost", Choice.ACCEPT, [lost], 5, 2),
    Kind("parcel_came_back", Choice.ACCEPT, [returned], 5, 1),
    Kind("refund_promised_and_never_made", Choice.ACCEPT, [promised], 9, 3),
    Kind("one_order_charged_two_times", Choice.ACCEPT, [one_order], 8, 2),
    Kind("paid_from_a_strangers_device", Choice.ACCEPT, [stranger], 8, 2),
    Kind("no_delivery_scan_yet", Choice.MORE_PROOF, [no_scan], 4, 1),
    Kind("refund_not_seen_in_the_bank", Choice.MORE_PROOF, [not_in_bank], 4, 1),
    Kind("second_invoice_is_absent", Choice.MORE_PROOF, [one_invoice], 3, 1),
    Kind("no_login_on_file", Choice.MORE_PROOF, [no_login], 3, 1),
    Kind(
        "raised_after_the_receipt_rule",
        Choice.MORE_PROOF, MERCHANT_IS_RIGHT, 6, 2, no_receipt="after",
    ),
]  # fmt: skip


def generate(seed: int = SEED) -> DisputeData:
    rng = Random(seed)
    ids: set[str] = set()
    disputes: list[Dispute] = []
    records: list[ProofRecord] = []
    answers: list[DisputeAnswer] = []
    for kind in KINDS:
        for n in range(kind.count):
            first, last = FIRST_DAY, LAST_DAY
            method: Method = "upi" if kind.no_receipt or rng.randrange(2) else "card"
            if kind.no_receipt == "before":
                last = RECEIPT_RULE - timedelta(days=1)
            if kind.no_receipt == "after":
                first = RECEIPT_RULE
            day = first + timedelta(days=rng.randint(0, (last - first).days))
            # The very last day of the old rule, and the very first of the new one.
            if n == 0 and kind.no_receipt:
                day = last if kind.no_receipt == "before" else first
            raised_at = datetime(
                day.year, day.month, day.day, rng.randint(9, 20), rng.randrange(60),
                tzinfo=IST,
            ).astimezone(UTC)  # fmt: skip
            file = File(rng, ids, raised_at, method, rng.randrange(300, 20_000) * 100)
            reason, proof = kind.recipes[n % len(kind.recipes)](file)
            if method == "upi" and not kind.no_receipt:
                receipt = file.receipt()
                proof += [receipt] if kind.choice == Choice.FIGHT else []
            dispute = file.dispute(reason)
            disputes.append(dispute)
            records += file.records
            answers.append(
                DisputeAnswer(
                    dispute_id=dispute.id,
                    split="practice" if n < kind.practice else "locked",
                    choice=kind.choice,
                    variant=kind.variant,
                    evidence_ids=proof if kind.choice != Choice.MORE_PROOF else [],
                )
            )
    # IDs are random, so sorting by ID hides the order they were made in.
    return DisputeData(
        disputes=sorted(disputes, key=attrgetter("id")),
        records=sorted(records, key=attrgetter("id")),
        answers=sorted(answers, key=attrgetter("dispute_id")),
    )


def load(session: Session, data: DisputeData) -> None:
    """Save everything or nothing. The caller commits."""
    for rows in (data.disputes, data.records, data.answers):
        if rows:
            session.execute(insert(type(rows[0])), [column_values(row) for row in rows])


def main() -> None:
    argparse.ArgumentParser(description="Load the 100 test disputes.").parse_args()
    engine = create_engine(Settings().database_url)
    with Session(engine) as session, session.begin():
        if session.scalar(select(DisputeAnswer.dispute_id).limit(1)) is not None:
            sys.exit("Nothing loaded: this database already holds the test disputes.")
        load(session, generate())
    print("Loaded 100 disputes: 30 for practice, 70 locked.")
