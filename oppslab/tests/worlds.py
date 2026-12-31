"""Puts a hand-built world into the database, to be rolled back after the test."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from oppslab.casefile import CaseFile, read_case
from oppslab.models import Payment, Record
from oppslab.rulebook import Reason
from oppslab.testdata.generator import (
    add_earlier_orders,
    raise_dispute,
    rule_in_force,
)
from oppslab.testdata.recipes import Recipe
from oppslab.testdata.world import Start, World

PLACED_AT = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)
RAISED_AT = PLACED_AT + timedelta(days=30)


def new_start(world: World, network: str = "UPI") -> Start:
    """A customer with two earlier orders, about to buy something."""
    shopper = world.shoppers[0]
    add_earlier_orders(world, shopper)
    return Start(shopper, PLACED_AT, network)


def file_for(
    session: Session, world: World, payment: Payment, reason: Reason
) -> CaseFile:
    """Dispute this payment, save everything, and read it back."""
    rule = rule_in_force(reason, payment.network, RAISED_AT)
    dispute = raise_dispute(world, payment, rule, RAISED_AT)
    parents_first: list[list[Record]] = [
        [shopper.record for shopper in world.shoppers],
        [*world.orders],
        [*world.payments],
        [*world.shipments],
        [*world.refunds],
        [
            *world.authorisations,
            *world.invoices,
            *world.statement_lines,
            *world.courier_events,
            *world.chat_messages,
            world.refund_policy,
            world.delivery_policy,
            dispute,
        ],
    ]
    for rows in parents_first:
        session.add_all(rows)
        session.flush()
    return read_case(session, dispute.id)


def play(
    session: Session, recipe: Recipe, reason: Reason, network: str = "UPI"
) -> CaseFile:
    """One of the generator's own stories, as a case file."""
    world = World(seed=7)
    outcome = recipe(world, new_start(world, network))
    return file_for(session, world, outcome.payment, reason)
