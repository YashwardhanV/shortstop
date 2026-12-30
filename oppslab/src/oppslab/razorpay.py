"""Reads disputes from Razorpay's test mode. It only ever reads.

https://razorpay.com/docs/api/disputes/fetch-all
"""

import sys
from collections.abc import Iterable, Iterator
from datetime import datetime

import httpx
from pydantic import BaseModel, ConfigDict
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from oppslab.config import Settings
from oppslab.models import Dispute

PAGE_SIZE = 100


class DisputeReason(BaseModel):
    model_config = ConfigDict(frozen=True)

    network: str | None = None
    gateway_code: str | None = None


class RazorpayDispute(BaseModel):
    """The parts of Razorpay's dispute that we keep."""

    model_config = ConfigDict(frozen=True)

    id: str
    payment_id: str
    amount: int
    currency: str
    # Left out when nothing has been deducted.
    amount_deducted: int = 0
    reason_code: str
    reason_description: str | None = None
    reason: DisputeReason = DisputeReason()
    status: str
    phase: str
    created_at: datetime
    respond_by: datetime


class DisputePage(BaseModel):
    # Both are left out when there is nothing to list.
    items: list[RazorpayDispute] = []
    has_more: bool = False


def open_client(
    settings: Settings, transport: httpx.BaseTransport | None = None
) -> httpx.Client:
    if settings.razorpay_key_id is None:
        raise ValueError("RAZORPAY_KEY_ID is not set")
    return httpx.Client(
        base_url="https://api.razorpay.com/v1",
        auth=(
            settings.razorpay_key_id,
            settings.razorpay_key_secret.get_secret_value(),
        ),
        transport=transport,
        timeout=20,
    )


def fetch_disputes(client: httpx.Client) -> Iterator[RazorpayDispute]:
    skip = 0
    while True:
        response = client.get("/disputes", params={"count": PAGE_SIZE, "skip": skip})
        response.raise_for_status()
        page = DisputePage.model_validate_json(response.text)
        yield from page.items
        if not page.has_more or not page.items:
            return
        skip += len(page.items)


def save_disputes(session: Session, disputes: Iterable[RazorpayDispute]) -> int:
    """Add new disputes and update known ones. The caller commits."""
    saved = 0
    for dispute in disputes:
        values = {
            "id": dispute.id,
            "payment_id": dispute.payment_id,
            "amount_paise": dispute.amount,
            "currency": dispute.currency,
            "amount_deducted_paise": dispute.amount_deducted,
            "network": dispute.reason.network,
            "gateway_code": dispute.reason.gateway_code,
            "reason_code": dispute.reason_code,
            "reason_description": dispute.reason_description,
            "status": dispute.status,
            "phase": dispute.phase,
            "created_at": dispute.created_at,
            "respond_by": dispute.respond_by,
        }
        session.execute(
            insert(Dispute)
            .values(values)
            .on_conflict_do_update(index_elements=[Dispute.id], set_=values)
        )
        saved += 1
    return saved


def main() -> None:
    settings = Settings()
    if settings.razorpay_key_id is None:
        sys.exit("Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET to a test key first.")
    engine = create_engine(settings.database_url)
    with open_client(settings) as client, Session(engine) as session, session.begin():
        saved = save_disputes(session, fetch_disputes(client))
    print(f"Saved {saved} disputes from Razorpay's test mode.")
