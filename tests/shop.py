"""A small shop with real rows, for trying proposals on the guard."""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from shortstop.guard import Decision, Policy, decide, load_policy
from shortstop.models import MismatchCase, Payment, Proposal, Refund
from shortstop.progress import add_proposal

NOON = datetime(2026, 12, 15, 6, 30, tzinfo=UTC)  # 12:00 in India.
RUPEES = 100

type Loader = Callable[[], Policy]


class Shop:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.sold = 0

    def sell(self, amount: int = 5_000 * RUPEES, customer: str | None = None) -> str:
        """A payment that has its own case. Returns the payment's ID."""
        self.sold += 1
        payment_id = f"pay_{self.sold}"
        with Session(self.engine) as session, session.begin():
            session.add_all(
                [
                    Payment(
                        id=payment_id,
                        order_id=f"order_{self.sold}",
                        customer_id=customer or f"cust_{self.sold}",
                        account_number="ACC-1",
                        amount_paise=amount,
                        status="captured",
                        method="upi",
                        created_at=NOON,
                    ),
                    MismatchCase(
                        id=f"case_{self.sold}",
                        balancetrail_run_id=uuid4(),
                        balancetrail_item_ref="line:2",
                        settlement_id=None,
                        status="MISSING_IN_LEDGER",
                        transaction_id=payment_id,
                        account_number="ACC-1",
                        gateway_amount_paise=amount,
                        gateway_date=None,
                        ledger_transaction_id=None,
                        ledger_account_number=None,
                        ledger_amount_paise=None,
                        ledger_date=None,
                        reason="No ledger transaction has this transaction ID",
                    ),
                ]
            )
        return payment_id

    def already_refunded(
        self, payment_id: str, amount: int, status: str = "processed"
    ) -> None:
        with Session(self.engine) as session, session.begin():
            session.add(
                Refund(
                    id=f"rfnd_{uuid4().hex}",
                    payment_id=payment_id,
                    amount_paise=amount,
                    status=status,
                    created_at=NOON,
                )
            )

    def propose(
        self,
        payment_id: str,
        amount: int,
        action: str = "REFUND_ONE_PAYMENT",
        *,
        case_id: str | None = None,
        destination: str | None = "the payment",
        evidence_ids: list[str] | None = None,
    ) -> UUID:
        proposal_id = uuid4()
        with Session(self.engine) as session, session.begin():
            add_proposal(
                session,
                Proposal(
                    id=proposal_id,
                    case_id=case_id or payment_id.replace("pay_", "case_"),
                    investigation_id=None,
                    position=None,
                    action=action,
                    payment_id=payment_id,
                    amount_paise=amount,
                    destination=(
                        payment_id if destination == "the payment" else destination
                    ),
                    evidence_ids=evidence_ids or [],
                ),
            )
        return proposal_id

    def refund(
        self, payment_id: str, amount: int, now: datetime = NOON, /, **limits: int
    ) -> Decision:
        """Propose a refund and ask the guard."""
        return self.ask(self.propose(payment_id, amount), now, **limits)

    def ask(
        self, proposal_id: UUID, now: datetime = NOON, /, **limits: int
    ) -> Decision:
        return decide(self.engine, proposal_id, now=lambda: now, load=rules(**limits))


def rules(**limits: int) -> Loader:
    return lambda: load_policy().model_copy(update=limits)
