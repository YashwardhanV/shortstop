"""Reads mismatches from BalanceTrail and saves them as cases."""

import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid5

import httpx
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from shortstop.config import Settings
from shortstop.models import CASE_STATUSES, MismatchCase
from shortstop.money import rupees_to_paise

PAGE_SIZE = 100


class Discrepancy(BaseModel):
    """One row of GET /reconciliations/{id}/discrepancies."""

    model_config = ConfigDict(alias_generator=to_camel, frozen=True)

    line_number: int | None
    transaction_id: str | None
    account_number: str | None
    gateway_amount: Decimal | None
    transaction_date: date | None
    ledger_transaction_id: str | None
    ledger_account_number: str | None
    ledger_amount: Decimal | None
    ledger_transaction_date: date | None
    status: str
    reason: str

    @property
    def item_ref(self) -> str:
        if self.line_number is not None:
            return f"line:{self.line_number}"
        return f"ledger:{self.ledger_transaction_id}"


@dataclass(frozen=True)
class ImportResult:
    saved: int
    already_saved: int
    skipped: int


def open_client(
    settings: Settings, transport: httpx.BaseTransport | None = None
) -> httpx.Client:
    return httpx.Client(
        base_url=settings.balancetrail_url,
        auth=(
            settings.balancetrail_username,
            settings.balancetrail_password.get_secret_value(),
        ),
        transport=transport,
        timeout=10,
    )


def fetch_discrepancies(client: httpx.Client, run_id: UUID) -> Iterator[Discrepancy]:
    page = 0
    while True:
        response = client.get(
            f"/reconciliations/{run_id}/discrepancies",
            params={"page": page, "size": PAGE_SIZE},
        )
        response.raise_for_status()
        # parse_float keeps 85.50 exact. The default would make it a float.
        body = json.loads(response.text, parse_float=Decimal)
        yield from map(Discrepancy.model_validate, body["content"])
        if body["last"]:
            return
        page += 1


def to_case_values(run_id: UUID, row: Discrepancy) -> dict[str, object]:
    def paise(rupees: Decimal | None) -> int | None:
        return None if rupees is None else rupees_to_paise(rupees)

    return {
        "id": f"case_{uuid5(run_id, row.item_ref).hex}",
        "balancetrail_run_id": run_id,
        "balancetrail_item_ref": row.item_ref,
        "status": row.status,
        "transaction_id": row.transaction_id,
        "account_number": row.account_number,
        "gateway_amount_paise": paise(row.gateway_amount),
        "gateway_date": row.transaction_date,
        "ledger_transaction_id": row.ledger_transaction_id,
        "ledger_account_number": row.ledger_account_number,
        "ledger_amount_paise": paise(row.ledger_amount),
        "ledger_date": row.ledger_transaction_date,
        "reason": row.reason,
    }


def import_run(client: httpx.Client, session: Session, run_id: UUID) -> ImportResult:
    """Save a run's mismatches. The caller commits.

    INVALID and DUPLICATE rows are faults in the uploaded file, not money to explain,
    so they are counted and left out.
    """
    saved = already_saved = skipped = 0
    for row in fetch_discrepancies(client, run_id):
        if row.status not in CASE_STATUSES:
            skipped += 1
            continue
        new_id = session.scalar(
            insert(MismatchCase)
            .values(to_case_values(run_id, row))
            .on_conflict_do_nothing()
            .returning(MismatchCase.id)
        )
        if new_id is None:
            already_saved += 1
        else:
            saved += 1
    return ImportResult(saved, already_saved, skipped)


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: shortstop-import RUN_ID")
    settings = Settings()
    engine = create_engine(settings.database_url)
    with open_client(settings) as client, Session(engine) as session, session.begin():
        result = import_run(client, session, UUID(sys.argv[1]))
    print(
        f"Saved {result.saved} cases, {result.already_saved} were already saved, "
        f"skipped {result.skipped} file problems."
    )
