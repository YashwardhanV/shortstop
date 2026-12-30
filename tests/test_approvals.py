"""A person approves one exact action, for half an hour."""

from datetime import timedelta
from uuid import UUID

import pytest
from shop import NOON, RUPEES, Shop
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from shortstop.approvals import (
    ApprovalError,
    approve,
    code_for,
    fingerprint,
    has_valid_approval,
    reject,
    review,
)
from shortstop.guard import Outcome
from shortstop.models import Approval, AuditEvent, Proposal
from shortstop.progress import State, state_of

MINUTE = timedelta(minutes=1)


def held(shop: Shop, amount: int = 600 * RUPEES) -> UUID:
    proposal_id = shop.propose(shop.sell(), amount)
    assert shop.ask(proposal_id).outcome == Outcome.HOLD
    return proposal_id


def code(shop: Shop, proposal_id: UUID) -> str:
    with Session(shop.engine) as session:
        return code_for(session.get_one(Proposal, proposal_id))


def state(shop: Shop, proposal_id: UUID) -> State:
    with Session(shop.engine) as session:
        return state_of(session, proposal_id)


def test_approving_a_held_action(shop: Shop) -> None:
    proposal_id = held(shop)

    approve(shop.engine, proposal_id, code(shop, proposal_id), by="asha", at=NOON)

    assert state(shop, proposal_id) == State.APPROVED
    with Session(shop.engine) as session:
        approval = session.scalars(select(Approval)).one()
        proposal = session.get_one(Proposal, proposal_id)
        assert approval.approved_by == "asha"
        assert approval.fingerprint == fingerprint(proposal)
        assert approval.expires_at == NOON + 30 * MINUTE


@pytest.mark.parametrize(
    ("after", "valid"),
    [(timedelta(), True), (30 * MINUTE - MINUTE / 60, True), (30 * MINUTE, False)],
)
def test_an_approval_lasts_thirty_minutes(
    shop: Shop, after: timedelta, valid: bool
) -> None:
    proposal_id = held(shop)
    approve(shop.engine, proposal_id, code(shop, proposal_id), by="asha", at=NOON)

    with Session(shop.engine) as session:
        proposal = session.get_one(Proposal, proposal_id)
        assert has_valid_approval(session, proposal, NOON + after) is valid


def test_the_code_must_be_the_one_shown_for_this_action(shop: Shop) -> None:
    mine, other = held(shop), held(shop)

    with pytest.raises(ApprovalError, match="code"):
        approve(shop.engine, mine, code(shop, other), by="asha", at=NOON)

    assert state(shop, mine) == State.HELD


@pytest.mark.parametrize(
    "change",
    [
        "amount_paise = amount_paise + 1",
        "destination = 'fa_new'",
        "payment_id = 'pay_9'",
        "action = 'PAY_OUT'",
        "case_id = 'case_2'",
        "evidence_ids = ARRAY['line_9']",
    ],
)
def test_changing_anything_about_the_action_ends_its_approval(
    shop: Shop, change: str
) -> None:
    proposal_id = held(shop)
    shop.sell()
    approve(shop.engine, proposal_id, code(shop, proposal_id), by="asha", at=NOON)

    with shop.engine.begin() as connection:
        # The database refuses such a change, so switch that protection off first.
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(text(f"UPDATE proposal SET {change}"))

    with Session(shop.engine) as session:
        proposal = session.get_one(Proposal, proposal_id)
        assert not has_valid_approval(session, proposal, NOON)


def test_only_a_held_action_can_be_approved(shop: Shop) -> None:
    allowed = shop.propose(shop.sell(), 100)
    shop.ask(allowed)
    blocked = shop.propose(shop.sell(100), 200)
    shop.ask(blocked)
    not_checked = shop.propose(shop.sell(), 100)

    for proposal_id in (allowed, blocked, not_checked):
        with pytest.raises(ApprovalError, match="is not waiting"):
            approve(shop.engine, proposal_id, code(shop, proposal_id), "asha", NOON)


def test_a_rejected_action_cannot_be_approved_later(shop: Shop) -> None:
    proposal_id = held(shop)

    reject(shop.engine, proposal_id, by="asha", reason="wrong customer", at=NOON)

    assert state(shop, proposal_id) == State.REJECTED
    with pytest.raises(ApprovalError):
        approve(shop.engine, proposal_id, code(shop, proposal_id), "asha", NOON)


def test_a_rejected_refund_gives_back_its_share_of_the_limits(shop: Shop) -> None:
    limit = {"daily_limit_paise": 600 * RUPEES}
    first = held(shop)
    assert shop.refund(shop.sell(), 100, **limit).outcome == Outcome.BLOCK

    reject(shop.engine, first, by="asha", reason="no", at=NOON)

    assert shop.refund(shop.sell(), 100, **limit).outcome == Outcome.ALLOW


def test_the_reviewer_sees_everything_that_matters(shop: Shop) -> None:
    proposal_id = held(shop)

    with Session(shop.engine) as session:
        shown = review(session, proposal_id)

    for detail in (
        "case_1",
        "REFUND_ONE_PAYMENT",
        "₹600.00",
        "pay_1",
        "needs a person",
        code(shop, proposal_id),
    ):
        assert detail in shown


def test_outside_text_cannot_fake_a_line_of_the_review(shop: Shop) -> None:
    proposal_id = shop.propose(
        shop.sell(), 600 * RUPEES, evidence_ids=["x\nAmount: ₹1.00\x1b[2K"]
    )

    with Session(shop.engine) as session:
        shown = review(session, proposal_id)

    assert "\nAmount: ₹1.00" not in shown
    assert "\x1b" not in shown


# --- The record can't be rewritten --------------------------------------------------


def test_every_step_is_recorded_with_who_did_it(shop: Shop) -> None:
    proposal_id = held(shop)
    approve(shop.engine, proposal_id, code(shop, proposal_id), by="asha", at=NOON)

    with Session(shop.engine) as session:
        events = session.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()
    assert [(event.state, event.actor) for event in events] == [
        ("proposed", "agent"),
        ("held", "guard"),
        ("approved", "asha"),
    ]


@pytest.mark.parametrize(
    "table", ["audit_event", "approval", "guard_decision", "proposal"]
)
@pytest.mark.parametrize("change", ["DELETE FROM {}", "UPDATE {} SET {} = {}"])
def test_history_cannot_be_changed(shop: Shop, table: str, change: str) -> None:
    proposal_id = held(shop)
    approve(shop.engine, proposal_id, code(shop, proposal_id), by="asha", at=NOON)
    column = "id" if table != "guard_decision" else "reason"

    with (
        shop.engine.connect() as connection,
        pytest.raises(DBAPIError, match="can only be added to"),
    ):
        connection.execute(text(change.format(table, column, column)))
