"""Copies the disputes of a Razorpay test account into the database.

This holds the Razorpay key, so like the executor it is a program of its own. The agent
never loads it.
"""

import argparse
from datetime import UTC, datetime

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Engine, create_engine
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from oppslab.models import Dispute, ProofRecord
from shortstop.config import Settings
from shortstop.razorpay import ExecutorSettings, Razorpay, UnclearError


class RazorpayDispute(BaseModel):
    """The fields we keep from Razorpay's dispute entity."""

    id: str = Field(pattern=r"^disp_\w+$")
    payment_id: str
    amount: int = Field(gt=0, strict=True)
    # Left out when nothing has been taken.
    amount_deducted: int = Field(default=0, ge=0, strict=True)
    reason: "RazorpayReason" = Field(default_factory=lambda: RazorpayReason())
    reason_code: str
    phase: str
    status: str
    respond_by: int
    created_at: int


class RazorpayReason(BaseModel):
    """The whole of it can be missing from a list of disputes."""

    network: str | None = None
    gateway_code: str | None = None


def import_disputes(engine: Engine, razorpay: Razorpay) -> int:
    """Save every dispute, or none if one of them can't be read."""
    try:
        found = [
            RazorpayDispute.model_validate(item) for item in razorpay.list_disputes()
        ]
    except ValidationError as error:
        raise UnclearError("Razorpay sent a dispute that can't be read") from error
    with Session(engine) as session, session.begin():
        for item in found:
            # The shop's own record of the payment says whose it was.
            payment = session.get(ProofRecord, item.payment_id)
            values = {
                "payment_id": item.payment_id,
                "customer_id": payment.customer_id if payment else None,
                "network": item.reason.network,
                "gateway_code": item.reason.gateway_code,
                "amount_paise": item.amount,
                "amount_deducted_paise": item.amount_deducted,
                "reason_code": item.reason_code,
                "phase": item.phase,
                "status": item.status,
                "respond_by": datetime.fromtimestamp(item.respond_by, UTC),
                "created_at": datetime.fromtimestamp(item.created_at, UTC),
            }
            session.execute(
                insert(Dispute)
                .values(id=item.id, **values)
                .on_conflict_do_update(index_elements=[Dispute.id], set_=values)
            )
    return len(found)


def main() -> None:
    argparse.ArgumentParser(
        description="Copy the disputes of a Razorpay test account."
    ).parse_args()
    engine = create_engine(Settings().database_url)
    count = import_disputes(engine, Razorpay(ExecutorSettings()))  # type: ignore[call-arg]
    print(f"Saved {count} disputes.")
