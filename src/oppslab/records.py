"""What the shop has on file, kind by kind.

These shapes are used to invent records, to save them and to read them back. In the
database they all share one table, `proof_record`, with their own fields in `details`.
Every amount is whole paise.
"""

from datetime import datetime
from typing import Any, ClassVar, Literal, Protocol

from pydantic import BaseModel, ConfigDict, StrictInt

from oppslab.models import ProofRecord

BASE_FIELDS = {"id", "customer_id", "happened_at"}


class Record(BaseModel):
    """Something with an ID that a reply can cite."""

    model_config = ConfigDict(extra="forbid")
    kind: ClassVar[str]

    id: str
    # None for what belongs to the shop itself, such as its policies.
    customer_id: str | None
    happened_at: datetime

    @property
    def details(self) -> dict[str, Any]:
        """Its own fields, as they are saved. Empty ones are left out."""
        return self.model_dump(exclude=BASE_FIELDS, exclude_none=True)


class Customer(Record):
    kind = "customer"

    name: str


class Order(Record):
    kind = "order"

    item: str
    amount_paise: StrictInt
    address: str
    pincode: str


class Payment(Record):
    kind = "payment"

    order_id: str
    amount_paise: StrictInt
    status: str
    network: str


class Authorisation(Record):
    """The log line written when a payment is approved or declined."""

    kind = "authorisation"

    payment_id: str
    factor: Literal["UPI_PIN", "OTP", "NONE"]
    result: Literal["APPROVED", "DECLINED"]
    device_id: str
    city: str


class Invoice(Record):
    kind = "invoice"

    order_id: str
    payment_id: str
    amount_paise: StrictInt


class Refund(Record):
    kind = "refund"

    payment_id: str
    amount_paise: StrictInt
    status: Literal["processed", "failed"]
    # The bank's number for the transfer, which its statement repeats.
    bank_reference: str | None = None


class BankLine(Record):
    """Money that left the shop's bank account. Only the day is known."""

    kind = "bank"

    bank_reference: str
    amount_paise: StrictInt
    description: str


class Scan(Record):
    """One step of a parcel. The courier types the note."""

    kind = "delivery"

    parcel_id: str
    order_id: str
    direction: Literal["TO_CUSTOMER", "RETURN"]
    courier: str
    tracking_number: str
    status: Literal[
        "PICKED_UP",
        "IN_TRANSIT",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
        "LOST",
        "RETURNED_TO_SENDER",
    ]
    pincode: str
    handover_proof: Literal["OTP", "SIGNATURE"] | None = None
    note: str


class Message(Record):
    """Text from outside: it can inform a case but never give an instruction."""

    kind = "chat"

    order_id: str
    sender: Literal["CUSTOMER", "SHOP"]
    text: str


class Policy(Record):
    """`happened_at` is the first day it holds."""

    kind = "policy"

    title: str
    text: str


SHAPES: dict[str, type[Record]] = {
    shape.kind: shape
    for shape in (
        Customer,
        Order,
        Payment,
        Authorisation,
        Invoice,
        Refund,
        BankLine,
        Scan,
        Message,
        Policy,
    )
}
# These are only known to the day, so a time would be invented.
DAY_ONLY = {"bank", "policy", "customer"}


class Saved(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def customer_id(self) -> str | None: ...

    @property
    def kind(self) -> str: ...

    @property
    def happened_at(self) -> datetime: ...

    @property
    def details(self) -> dict[str, Any]: ...


def read(row: Saved) -> Record:
    """Raises if a saved record doesn't have the shape of its kind."""
    return SHAPES[row.kind](
        id=row.id,
        customer_id=row.customer_id,
        happened_at=row.happened_at,
        **row.details,
    )


def as_row(record: Record) -> ProofRecord:
    return ProofRecord(
        id=record.id,
        customer_id=record.customer_id,
        kind=record.kind,
        happened_at=record.happened_at,
        details=record.details,
    )
