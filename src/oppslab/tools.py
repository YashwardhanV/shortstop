"""The two lookups of the dispute agent, through the same read-only login."""

from datetime import datetime
from typing import Any

from oppslab.models import Dispute, ProofRecord
from shortstop.tools import Result, Row, Toolbox, valid_id


class DisputeRow(Row):
    id: str
    payment_id: str
    order_id: str | None
    customer_id: str | None
    reason: str | None
    method: str | None
    amount_paise: int
    status: str
    respond_by: datetime
    created_at: datetime


class RecordRow(Row):
    id: str
    kind: str
    happened_at: datetime
    details: dict[str, Any]


class DisputeToolbox(Toolbox):
    def get_dispute(self, dispute_id: str) -> Result[DisputeRow]:
        return self._find(DisputeRow, Dispute, Dispute.id == valid_id(dispute_id))

    def get_records(self, customer_id: str) -> Result[RecordRow]:
        """Everything the shop has on file about one customer."""
        return self._find(
            RecordRow, ProofRecord, ProofRecord.customer_id == valid_id(customer_id)
        )
