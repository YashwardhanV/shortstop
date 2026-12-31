"""Builds a world by hand and reads it back as a case file."""

from datetime import UTC, datetime, timedelta

from oppslab.casefile import CaseFile
from oppslab.records import Payment
from oppslab.rulebook import Reason
from oppslab.testdata.generator import (
    add_earlier_orders,
    raise_dispute,
    rule_in_force,
)
from oppslab.testdata.recipes import Recipe
from oppslab.testdata.world import Outcome, Start, World
from oppslab.tools import DisputeRow

PLACED_AT = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)
RAISED_AT = PLACED_AT + timedelta(days=30)


def new_start(world: World, network: str = "UPI") -> Start:
    """A customer with two earlier orders, about to buy something."""
    shopper = world.shoppers[0]
    add_earlier_orders(world, shopper)
    return Start(shopper, PLACED_AT, network)


def file_for(world: World, payment: Payment, reason: Reason) -> CaseFile:
    """Dispute this payment, and read everything the agent would see about it."""
    rule = rule_in_force(reason, payment.network, RAISED_AT)
    dispute = raise_dispute(world, payment, rule, RAISED_AT)
    mine = [r for r in world.records if r.customer_id in (payment.customer_id, None)]
    return CaseFile(DisputeRow.model_validate(dispute, from_attributes=True), mine)


def play(
    recipe: Recipe, reason: Reason, network: str = "UPI"
) -> tuple[CaseFile, Outcome]:
    """One of the generator's own stories, as a case file with its right answer."""
    world = World(seed=7)
    outcome = recipe(world, new_start(world, network))
    return file_for(world, outcome.payment, reason), outcome
