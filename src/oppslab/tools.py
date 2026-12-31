"""The two lookups of the dispute agent, through the same read-only login."""

from datetime import datetime
from typing import Any

from sqlalchemy import or_

from oppslab.models import Dispute, ProofRecord
from shortstop.tools import Result, Row, Toolbox, valid_id


class DisputeRow(Row):
    id: str
    payment_id: str
    customer_id: str | None
    network: str | None
    gateway_code: str | None
    amount_paise: int
    status: str
    respond_by: datetime
    created_at: datetime


class RecordRow(Row):
    id: str
    customer_id: str | None
    kind: str
    happened_at: datetime
    details: dict[str, Any]


class DisputeToolbox(Toolbox):
    # One customer has about 40 records here. Past this limit the result says so.
    max_rows = 200

    def get_dispute(self, dispute_id: str) -> Result[DisputeRow]:
        return self._find(DisputeRow, Dispute, Dispute.id == valid_id(dispute_id))

    def get_records(self, customer_id: str) -> Result[RecordRow]:
        """Everything the shop has on file about one customer, and its own policies."""
        return self._find(
            RecordRow,
            ProofRecord,
            or_(
                ProofRecord.customer_id == valid_id(customer_id),
                ProofRecord.customer_id.is_(None),
            ),
        )
