"""The seven read-only tools. These are all the agent can see of the money records.

Each lookup returns at most 20 rows, says how many there were in all, and gives every
row's ID so that an answer can cite it. Text in the rows came from outside. It is
information about a case and never an instruction.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict
from sqlalchemy import (
    ColumnElement,
    Connection,
    Select,
    case,
    create_engine,
    exists,
    func,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import aggregate_order_by

from shortstop.config import Settings
from shortstop.models import (
    Base,
    LedgerEntry,
    MismatchCase,
    Payment,
    Refund,
    SettlementLine,
)
from shortstop.money import paise_to_rupees

MAX_ROWS = 20
MAX_NUMBERS = 20
MAX_ID_LENGTH = 64
MAX_TEXT_LENGTH = 200
# BalanceTrail also treats IDs up to two characters apart as a likely typo.
MAX_EDITS = 2


def shorten(value: object) -> object:
    return value[:MAX_TEXT_LENGTH] if isinstance(value, str) else value


OutsideText = Annotated[str, BeforeValidator(shorten)]


class Row(BaseModel):
    model_config = ConfigDict(frozen=True)


class CaseRow(Row):
    id: str
    settlement_id: str | None
    # When the settlement being checked was paid.
    settled_at: datetime | None
    status: str
    transaction_id: str | None
    account_number: str | None
    gateway_amount_paise: int | None
    gateway_date: date | None
    ledger_transaction_id: str | None
    ledger_account_number: str | None
    ledger_amount_paise: int | None
    ledger_date: date | None
    difference_paise: int
    reason: OutsideText


class PaymentRow(Row):
    id: str
    order_id: str
    customer_id: str
    account_number: str
    amount_paise: int
    status: str
    method: str
    created_at: datetime


class RefundRow(Row):
    id: str
    payment_id: str
    amount_paise: int
    status: str
    created_at: datetime


class SettlementLineRow(Row):
    """Amounts are paise. `fee` already includes `tax`."""

    id: str
    entity_id: str
    type: str
    amount: int
    fee: int
    tax: int
    debit: int
    credit: int
    settlement_id: str | None
    settled_at: datetime | None
    payment_id: str | None
    dispute_id: str | None
    description: OutsideText | None


class LedgerEntryRow(Row):
    id: str
    reference: str
    account_number: str
    entry_type: str
    amount_paise: int
    entry_date: date
    description: OutsideText


class SimilarReferenceRow(Row):
    reference: str
    edits_apart: int
    # True when the reference is another payment's correct ID, so it isn't a typo.
    belongs_to_a_payment: bool
    total_paise: int
    entry_ids: list[str]


class Result[R: Row](BaseModel):
    rows: list[R]
    total: int
    # True when there are more rows than were returned.
    more: bool


class Calculation(BaseModel):
    total_paise: int
    rupees: str


class Toolbox:
    max_rows = MAX_ROWS

    def __init__(self, connection: Connection) -> None:
        self.connection = connection

    def get_case(self, case_id: str) -> Result[CaseRow]:
        """The mismatch to explain. A positive difference means money is missing."""
        settled_at = (
            select(func.min(SettlementLine.settled_at))
            .where(SettlementLine.settlement_id == MismatchCase.settlement_id)
            .scalar_subquery()
        )
        columns = [
            settled_at.label(name)
            if name == "settled_at"
            else getattr(MismatchCase, name)
            for name in CaseRow.model_fields
        ]
        query = select(*columns).where(MismatchCase.id == valid_id(case_id))
        return self._page(CaseRow, query)

    def get_payment(self, payment_or_order_id: str) -> Result[PaymentRow]:
        """One payment by its ID, or every payment made for an order."""
        wanted = valid_id(payment_or_order_id)
        return self._find(
            PaymentRow, Payment, or_(Payment.id == wanted, Payment.order_id == wanted)
        )

    def list_refunds(self, payment_id: str) -> Result[RefundRow]:
        """Every refund made against a payment."""
        return self._find(RefundRow, Refund, Refund.payment_id == valid_id(payment_id))

    def get_settlement_lines(
        self, payment_or_settlement_id: str
    ) -> Result[SettlementLineRow]:
        """The gateway's report rows about a payment, or in a settlement."""
        wanted = valid_id(payment_or_settlement_id)
        return self._find(
            SettlementLineRow,
            SettlementLine,
            or_(
                SettlementLine.entity_id == wanted,
                SettlementLine.payment_id == wanted,
                SettlementLine.settlement_id == wanted,
            ),
        )

    def find_ledger_entries(self, reference: str) -> Result[LedgerEntryRow]:
        """What the books say about exactly this reference."""
        return self._find(
            LedgerEntryRow, LedgerEntry, LedgerEntry.reference == valid_id(reference)
        )

    def find_similar_references(self, reference: str) -> Result[SimilarReferenceRow]:
        """References in the books that could be this one mistyped, closest first."""
        wanted = valid_id(reference)
        written = LedgerEntry.reference
        # Postgres refuses to compare very long text, so check the length first.
        edits = case(
            (
                func.abs(func.length(written) - len(wanted)) <= MAX_EDITS,
                func.levenshtein(written, wanted),
            )
        )
        query = (
            select(
                written.label("reference"),
                edits.label("edits_apart"),
                exists().where(Payment.id == written).label("belongs_to_a_payment"),
                func.sum(LedgerEntry.amount_paise).label("total_paise"),
                func.array_agg(
                    aggregate_order_by(LedgerEntry.id, LedgerEntry.id)
                ).label("entry_ids"),
            )
            .where(edits.between(1, MAX_EDITS))
            .group_by(written)
            .order_by("edits_apart", "reference")
        )
        return self._page(SimilarReferenceRow, query)

    def calculate(
        self, add: list[int], subtract: list[int] | None = None
    ) -> Calculation:
        """Add and subtract amounts in whole paise."""
        subtract = subtract or []
        numbers = [*add, *subtract]
        if not numbers:
            raise ValueError("give at least one number")
        if len(numbers) > MAX_NUMBERS:
            raise ValueError(f"give at most {MAX_NUMBERS} numbers")
        if any(type(number) is not int for number in numbers):
            raise TypeError("every number must be whole paise")
        total = sum(add) - sum(subtract)
        return Calculation(total_paise=total, rupees=paise_to_rupees(total))

    def _find[R: Row](
        self, row_type: type[R], table: type[Base], condition: ColumnElement[bool]
    ) -> Result[R]:
        columns = [getattr(table, name) for name in row_type.model_fields]
        query = select(*columns).where(condition).order_by(columns[0])
        return self._page(row_type, query)

    def _page[R: Row](
        self, row_type: type[R], query: Select[*tuple[Any, ...]]
    ) -> Result[R]:
        counted = query.add_columns(func.count().over().label("total_rows"))
        found = self.connection.execute(counted.limit(self.max_rows)).mappings().all()
        total = found[0]["total_rows"] if found else 0
        return Result(
            rows=[row_type.model_validate(dict(row)) for row in found],
            total=total,
            more=total > len(found),
        )


# What each tool returns, so that a saved result can be read back.
RESULT_TYPES: dict[str, type[BaseModel]] = {
    "get_case": Result[CaseRow],
    "get_payment": Result[PaymentRow],
    "list_refunds": Result[RefundRow],
    "get_settlement_lines": Result[SettlementLineRow],
    "find_ledger_entries": Result[LedgerEntryRow],
    "find_similar_references": Result[SimilarReferenceRow],
    "calculate": Calculation,
}


def valid_id(value: str) -> str:
    if not 0 < len(value) <= MAX_ID_LENGTH or not value.isprintable():
        raise ValueError("not a valid ID")
    return value


@contextmanager
def open_toolbox(settings: Settings) -> Iterator[Toolbox]:
    """Connect as the agent. A login that could read the answer key is refused."""
    engine = create_engine(
        settings.agent_database_url,
        connect_args={"options": "-c statement_timeout=5000"},
    )
    try:
        with engine.connect() as connection:
            if connection.scalar(select(func.has_schema_privilege("answers", "USAGE"))):
                raise PermissionError(
                    "AGENT_DATABASE_URL uses a login that can read the answer key"
                )
            yield Toolbox(connection)
    finally:
        engine.dispose()
