"""Reads a visitor's settlement report and books, and finds what doesn't match.

BalanceTrail does this for real. This is a small stand-in, so that somebody can try
Shortstop on two CSV files. Whatever is in the files came from outside: every value is
checked here, and text in them is never an instruction.
"""

import csv
import io
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from shortstop.models import (
    Base,
    LedgerEntry,
    MismatchCase,
    Payment,
    Refund,
    SettlementLine,
)
from shortstop.money import paise_to_rupees, rupees_to_paise
from shortstop.tools import MAX_EDITS, MAX_ID_LENGTH, MAX_TEXT_LENGTH

MAX_BYTES = 1_000_000
MAX_ROWS = 1_000
MAX_CASES = 25
MOST_RUPEES = Decimal(1_000_000_000)
# In shorter IDs, two characters are too much of the ID to call it a typo.
LONG_ENOUGH_FOR_A_TYPO = 8

IST = timezone(timedelta(hours=5, minutes=30))
NOT_GIVEN = "not given"
ONLY_IN_BOOKS = "not in the gateway's report"

REPORT_NEEDS = ("entity_id", "type", "amount", "settlement_id", "settled_at")
BOOKS_NEED = ("reference", "type", "amount", "date")

LINE_TYPES = ("payment", "refund", "transfer", "adjustment")
ENTRY_TYPES = ("PAYMENT", "FEE", "REFUND", "TRANSFER")


class FileProblem(Exception):  # noqa: N818  It is the visitor's file, not our error.
    """Something in a file can't be used. The message is for the person."""


@dataclass(frozen=True)
class Report:
    lines: list[SettlementLine]
    payments: list[Payment]
    refunds: list[Refund]
    # True when the file says which account each payment belongs to.
    has_accounts: bool

    @property
    def settlements(self) -> list[tuple[str, datetime]]:
        """Each settlement with the time it was paid, the earliest first."""
        paid: dict[str, datetime] = {}
        for line in self.lines:
            assert line.settlement_id is not None and line.settled_at is not None
            earliest = paid.get(line.settlement_id, line.settled_at)
            paid[line.settlement_id] = min(earliest, line.settled_at)
        return sorted(paid.items(), key=lambda item: (item[1], item[0]))


@dataclass(frozen=True)
class Upload:
    """Everything that goes into the visitor's own database."""

    lines: list[SettlementLine]
    payments: list[Payment]
    refunds: list[Refund]
    entries: list[LedgerEntry]
    cases: list[MismatchCase]
    matched: int
    # What was left out, in words for the person.
    left_out: list[str] = field(default_factory=list)

    def tables(self) -> list[list[Base]]:
        """Parents before children, so the foreign keys are satisfied."""
        return [
            list(self.payments),
            list(self.refunds),
            list(self.lines),
            list(self.entries),
            list(self.cases),
        ]


# --- Reading ------------------------------------------------------------------------


@dataclass(frozen=True)
class CsvRow:
    file: str
    number: int
    values: dict[str, str]

    def problem(self, column: str, why: str) -> FileProblem:
        return FileProblem(f"{self.file}, row {self.number}, `{column}`: {why}")

    def text(self, column: str) -> str | None:
        value = self.values.get(column, "")
        if not value:
            return None
        if not value.isprintable():
            raise self.problem(column, "it has characters that can't be shown")
        return value[:MAX_TEXT_LENGTH]

    def an_id(self, column: str) -> str | None:
        value = self.text(column)
        if value is not None and len(self.values[column]) > MAX_ID_LENGTH:
            raise self.problem(column, f"longer than {MAX_ID_LENGTH} characters")
        return value

    def needed_id(self, column: str) -> str:
        value = self.an_id(column)
        if value is None:
            raise self.problem(column, "it is empty")
        return value

    def paise(self, column: str) -> int | None:
        value = self.values.get(column, "")
        if not value:
            return None
        plain = value.replace("₹", "").replace(",", "").strip()
        try:
            rupees = Decimal(plain)
            if not rupees.is_finite() or abs(rupees) > MOST_RUPEES:
                raise ValueError
            return rupees_to_paise(rupees)
        except (InvalidOperation, ValueError):
            raise self.problem(
                column, "not an amount in rupees, like 1499.50"
            ) from None

    def needed_paise(self, column: str) -> int:
        paise = self.paise(column)
        if paise is None:
            raise self.problem(column, "it is empty")
        return paise

    def at(self, column: str) -> datetime | None:
        """A date, with or without a time. Times without a zone are Indian."""
        value = self.values.get(column, "")
        if not value:
            return None
        day_first = re.match(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})(.*)", value)
        if day_first:
            day, month, year, rest = day_first.groups()
            value = f"{year}-{month:0>2}-{day:0>2}{rest}"
        try:
            found = datetime.fromisoformat(value)
            if found.tzinfo is None:
                found = found.replace(tzinfo=IST)
            # Both, because at the ends of the calendar one can work without the other.
            return found.astimezone(IST).astimezone(UTC)
        except (ValueError, OverflowError):
            raise self.problem(
                column, "not a date, like 2026-12-31 or 31/12/2026"
            ) from None

    def needed_at(self, column: str) -> datetime:
        found = self.at(column)
        if found is None:
            raise self.problem(column, "it is empty")
        return found


def read_rows(file: str, content: bytes, needs: tuple[str, ...]) -> list[CsvRow]:
    if len(content) > MAX_BYTES:
        raise FileProblem(f"{file} is larger than 1 MB")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise FileProblem(f"{file} isn't a CSV file saved as UTF-8") from None
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = [
            re.sub(r"\W+", "_", name.strip().lower()).strip("_")
            for name in next(reader, [])
        ]
        missing = [name for name in needs if name not in header]
        if missing:
            raise FileProblem(f"{file} has no column called {', '.join(missing)}")
        rows: list[CsvRow] = []
        for number, cells in enumerate(reader, start=2):
            if not any(cell.strip() for cell in cells):
                continue
            if len(rows) == MAX_ROWS:
                raise FileProblem(f"{file} has more than {MAX_ROWS} rows")
            values = dict(zip(header, (c.strip() for c in cells), strict=False))
            rows.append(CsvRow(file, number, values))
    except csv.Error:
        raise FileProblem(f"{file} isn't a CSV file") from None
    if not rows:
        raise FileProblem(f"{file} has no rows")
    return rows


def read_report(content: bytes) -> Report:
    lines, payments, refunds = [], {}, {}
    rows = read_rows("The settlement report", content, REPORT_NEEDS)
    has_accounts = all(
        row.values.get("account_number")
        for row in rows
        if row.values.get("type", "").lower() == "payment"
    )
    for row in rows:
        line = report_line(row)
        lines.append(line)
        if line.type == "payment":
            if line.entity_id in payments:
                raise row.problem("entity_id", "this payment is in the file twice")
            if line.amount == 0:
                raise row.problem("amount", "a payment can't be ₹0")
            payments[line.entity_id] = Payment(
                id=line.entity_id,
                # Without an order, the payment is an order of its own.
                order_id=line.order_id or line.entity_id,
                customer_id=row.an_id("customer_id") or line.entity_id,
                account_number=row.an_id("account_number") or NOT_GIVEN,
                amount_paise=line.amount,
                status="captured",
                method=line.method or NOT_GIVEN,
                created_at=line.created_at,
            )
    for line in lines:
        # A refund of a payment from an earlier report has nothing to hang on to.
        if line.type == "refund" and line.payment_id in payments and line.amount:
            if line.entity_id in refunds:
                raise FileProblem(
                    f"The settlement report has refund {line.entity_id} twice"
                )
            refunds[line.entity_id] = Refund(
                id=line.entity_id,
                payment_id=line.payment_id,
                amount_paise=line.amount,
                status="processed",
                created_at=line.created_at,
            )
    return Report(lines, list(payments.values()), list(refunds.values()), has_accounts)


def report_line(row: CsvRow) -> SettlementLine:
    kind = (row.text("type") or "").lower()
    if kind not in LINE_TYPES:
        raise row.problem("type", f"it must be one of {', '.join(LINE_TYPES)}")
    amount = abs(row.needed_paise("amount"))
    fee, tax = row.paise("fee") or 0, row.paise("tax") or 0
    credit, debit = row.paise("credit"), row.paise("debit")
    if credit is None and debit is None:
        credit = amount - fee if kind == "payment" else 0
        debit = 0 if kind == "payment" else amount
    for column, paise in (
        ("fee", fee),
        ("tax", tax),
        ("credit", credit or 0),
        ("debit", debit or 0),
    ):
        if paise < 0:
            raise row.problem(column, "it can't be below zero")
    settled_at = row.needed_at("settled_at")
    return SettlementLine(
        id=f"report_row_{row.number}",
        entity_id=row.needed_id("entity_id"),
        type=kind,
        debit=debit or 0,
        credit=credit or 0,
        amount=amount,
        currency="INR",
        fee=fee,
        tax=tax,
        on_hold=False,
        settled=True,
        created_at=row.at("created_at") or settled_at,
        settled_at=settled_at,
        settlement_id=row.needed_id("settlement_id"),
        posted_at=None,
        credit_type="default",
        description=row.text("description"),
        notes=None,
        payment_id=None if kind == "payment" else row.an_id("payment_id"),
        settlement_utr=None,
        order_id=row.an_id("order_id"),
        order_receipt=None,
        method=row.text("method"),
        card_network=None,
        card_issuer=None,
        card_type=None,
        dispute_id=row.an_id("dispute_id"),
    )


def read_books(content: bytes) -> list[LedgerEntry]:
    return [book_entry(row) for row in read_rows("The books", content, BOOKS_NEED)]


def book_entry(row: CsvRow) -> LedgerEntry:
    kind = (row.text("type") or "").upper()
    if kind not in ENTRY_TYPES:
        raise row.problem("type", f"it must be one of {', '.join(ENTRY_TYPES)}")
    amount = abs(row.needed_paise("amount"))
    if amount == 0:
        raise row.problem("amount", "it can't be ₹0")
    return LedgerEntry(
        id=f"book_row_{row.number}",
        reference=row.needed_id("reference"),
        account_number=row.an_id("account_number") or NOT_GIVEN,
        entry_type=kind,
        # Money in is positive and money out negative, however the file writes it.
        amount_paise=amount if kind == "PAYMENT" else -amount,
        entry_date=row.needed_at("date").astimezone(IST).date(),
        description=row.text("description") or "",
    )


# --- Matching -----------------------------------------------------------------------


@dataclass(frozen=True)
class Found:
    status: str
    reason: str
    line: SettlementLine | None
    entry: LedgerEntry | None
    arrived: int | None
    booked: int | None

    @property
    def size(self) -> int:
        return abs((self.booked or 0) - (self.arrived or 0))


def match(report: Report, entries: list[LedgerEntry], settlement_id: str) -> Upload:
    """Compare one settlement with the books. The rest of the report is background."""
    paid = dict(report.settlements)
    if settlement_id not in paid:
        raise FileProblem(f"The settlement report has no settlement {settlement_id}")
    settled_at = paid[settlement_id]
    booked: dict[str, list[LedgerEntry]] = {}
    for entry in entries:
        booked.setdefault(entry.reference, []).append(entry)
    payments = [with_account(p, booked, report.has_accounts) for p in report.payments]
    accounts = {payment.id: payment.account_number for payment in payments}

    here: dict[str, list[SettlementLine]] = {}
    nameless = 0
    for line in report.lines:
        if line.settlement_id == settlement_id:
            about = line.entity_id if line.type == "payment" else line.payment_id
            if about is None:
                nameless += 1
            else:
                here.setdefault(about, []).append(line)
    # Only a payment that was settled here can be compared as a whole.
    own_line = {
        payment_id: line
        for payment_id, lines in here.items()
        for line in lines
        if line.type == "payment"
    }
    older = len(here.keys() - own_line.keys())

    found = [
        difference
        for payment_id, line in own_line.items()
        if (
            difference := compare(
                line,
                accounts[payment_id] if report.has_accounts else None,
                sum(row.credit - row.debit for row in here[payment_id]),
                booked.get(payment_id, []),
            )
        )
    ]
    matched = len(own_line) - len(found)

    in_report = {payment.id: payment for payment in payments}
    settled = {
        line.entity_id: line.settled_at
        for line in report.lines
        if line.type == "payment"
    }
    # The newest sale that this settlement paid for. Anything newer isn't due yet.
    due = max(
        (
            booked[payment_id][0].entry_date
            for payment_id in own_line.keys() & booked.keys()
        ),
        default=settled_at.astimezone(IST).date(),
    )
    not_booked = [f.line.entity_id for f in found if f.line and f.entry is None]
    for reference, rows in booked.items():
        if reference in own_line:
            continue
        when = settled.get(reference)
        first = min(rows, key=lambda entry: entry.entry_date)
        if when is not None and when <= settled_at:
            continue  # An earlier settlement already paid it.
        if first.entry_date > due:
            continue
        if when is None and looks_like_one_of(reference, not_booked):
            continue  # Probably a typo, which the other half's case is about.
        sale = sum(e.amount_paise for e in rows if e.entry_type == "PAYMENT")
        if sale == 0:
            continue
        if reference not in in_report:
            in_report[reference] = only_in_books(reference, sale, first)
        found.append(
            Found(
                "MISSING_IN_GATEWAY",
                "Ledger transaction dated within this file's date range "
                "is not in the gateway file",
                None,
                first,
                None,
                sum(entry.amount_paise for entry in rows),
            )
        )

    found.sort(key=lambda difference: -difference.size)
    left_out = []
    if len(found) > MAX_CASES:
        left_out.append(
            f"Only the {MAX_CASES} largest of {len(found)} differences are shown."
        )
    if older:
        left_out.append(
            f"{older} payments only have a refund or an adjustment in this "
            "settlement, and were settled earlier. Those aren't compared."
        )
    if nameless:
        left_out.append(f"{nameless} rows of the report don't name a payment.")
    return Upload(
        lines=report.lines,
        payments=list(in_report.values()),
        refunds=report.refunds,
        entries=entries,
        cases=list(as_cases(found[:MAX_CASES], settlement_id, accounts)),
        matched=matched,
        left_out=left_out,
    )


def compare(
    line: SettlementLine, account: str | None, arrived: int, rows: list[LedgerEntry]
) -> Found | None:
    if not rows:
        reason = "No ledger transaction has this transaction ID"
        return Found("MISSING_IN_LEDGER", reason, line, None, arrived, None)
    booked = sum(entry.amount_paise for entry in rows)
    if arrived != booked:
        reason = (
            f"Differs in amount (gateway {paise_to_rupees(arrived)}, "
            f"ledger {paise_to_rupees(booked)})"
        )
        return Found("AMOUNT_MISMATCH", reason, line, rows[0], arrived, booked)
    written = rows[0].account_number
    if account is not None and written not in (account, NOT_GIVEN):
        reason = f"Differs in account (gateway {account}, ledger {written})"
        return Found("ACCOUNT_MISMATCH", reason, line, rows[0], arrived, booked)
    return None


def with_account(
    payment: Payment, booked: dict[str, list[LedgerEntry]], known: bool
) -> Payment:
    """If the report has no accounts, use the books', so that they can't differ."""
    if not known and payment.id in booked:
        payment.account_number = booked[payment.id][0].account_number
    return payment


def only_in_books(reference: str, sale: int, entry: LedgerEntry) -> Payment:
    """What the books claim, marked so that nobody takes it for the gateway's word."""
    return Payment(
        id=reference,
        order_id=reference,
        customer_id=reference,
        account_number=entry.account_number,
        amount_paise=sale,
        status=ONLY_IN_BOOKS,
        method=NOT_GIVEN,
        created_at=midnight(entry.entry_date),
    )


def midnight(day: date) -> datetime:
    return datetime.combine(day, time(), IST).astimezone(UTC)


def as_cases(
    found: Iterable[Found], settlement_id: str, accounts: dict[str, str]
) -> Iterator[MismatchCase]:
    run_id = uuid4()
    for number, item in enumerate(found, start=1):
        line, entry = item.line, item.entry
        reference = line.entity_id if line else entry.reference if entry else ""
        yield MismatchCase(
            id=f"case_{number:02d}",
            balancetrail_run_id=run_id,
            balancetrail_item_ref=(
                f"line:{line.id.removeprefix('report_row_')}"
                if line
                else f"ledger:{reference}"
            ),
            settlement_id=settlement_id,
            status=item.status,
            transaction_id=line.entity_id if line else None,
            account_number=accounts[line.entity_id] if line else None,
            gateway_amount_paise=item.arrived,
            gateway_date=(
                line.settled_at.astimezone(IST).date()
                if line and line.settled_at
                else None
            ),
            ledger_transaction_id=entry.reference if entry else None,
            ledger_account_number=entry.account_number if entry else None,
            ledger_amount_paise=item.booked,
            ledger_date=entry.entry_date if entry else None,
            reason=item.reason,
        )


def looks_like_one_of(reference: str, others: Iterable[str]) -> bool:
    return len(reference) >= LONG_ENOUGH_FOR_A_TYPO and any(
        close(reference, other) for other in others
    )


def close(a: str, b: str) -> bool:
    """Whether two IDs are at most MAX_EDITS apart. Gives up as soon as they aren't."""
    if abs(len(a) - len(b)) > MAX_EDITS:
        return False
    before = list(range(len(b) + 1))
    for i, x in enumerate(a, start=1):
        row = [i]
        for j, y in enumerate(b, start=1):
            row.append(min(before[j] + 1, row[-1] + 1, before[j - 1] + (x != y)))
        if min(row) > MAX_EDITS:
            return False
        before = row
    return before[-1] <= MAX_EDITS
