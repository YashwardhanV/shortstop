"""Cases where the amount fits a rule exactly, but the rule would still be wrong.

The 200 generated cases contain none of these, so each one is built by hand.
"""

from collections.abc import Callable

import pytest
from sqlalchemy.orm import Session

from shortstop.models import Payment
from shortstop.rules import explain
from shortstop.testdata.generator import Outcome, Settlement, World, report
from shortstop.tools import MAX_ROWS, Toolbox

type Trap = Callable[[World, Settlement], Outcome]


def paid_in_an_earlier_settlement(world: World, now: Settlement) -> Outcome:
    payment = world.pay(now)
    line = world.settle(payment, world.settlements[0])
    world.book(payment, fee=line.fee)
    return Outcome(payment, [], in_gateway=False)


def refund_belongs_to_another_settlement(world: World, now: Settlement) -> Outcome:
    payment = world.pay(now)
    line = world.settle(payment, now)
    world.refund(payment, 5_000, world.after(now))
    world.deduct(payment, 5_000, now, dispute=False)
    world.book(payment, fee=line.fee)
    return Outcome(payment, [])


def fee_is_already_booked(world: World, now: Settlement) -> Outcome:
    payment = world.pay(now)
    line = world.settle(payment, now)
    world.deduct(payment, line.fee, now, dispute=False)
    world.book(payment, fee=line.fee)
    return Outcome(payment, [])


def refund_is_already_booked(world: World, now: Settlement) -> Outcome:
    payment = world.pay(now)
    line = world.settle(payment, now)
    world.refund(payment, 3_000, now)
    world.deduct(payment, 3_000, now, dispute=False)
    world.book(payment, fee=line.fee, refund=3_000)
    return Outcome(payment, [])


def too_many_settlement_lines_to_see(world: World, now: Settlement) -> Outcome:
    payment = world.pay(now)
    line = world.settle(payment, now)
    line.id = "line_0"  # Sorts first, so the rule does see the fee.
    for _ in range(MAX_ROWS):
        world.deduct(payment, 100, world.after(now), dispute=False)
    world.book(payment)
    return Outcome(payment, [])


def too_many_ledger_entries_to_see(world: World, now: Settlement) -> Outcome:
    payment = world.pay(now)
    line = world.settle(payment, now)
    _, fee = world.book(payment, fee=line.fee)
    fee.id = "led_zzz"  # Sorts last, so the rule can't see that the fee is booked.
    for _ in range(MAX_ROWS):
        world.book(payment, sale=1)
    world.deduct(payment, line.fee - MAX_ROWS, now, dispute=False)
    return Outcome(payment, [])


@pytest.mark.parametrize(
    "trap",
    [
        paid_in_an_earlier_settlement,
        refund_belongs_to_another_settlement,
        fee_is_already_booked,
        refund_is_already_booked,
        too_many_settlement_lines_to_see,
        too_many_ledger_entries_to_see,
    ],
)
def test_the_rules_do_not_fall_for(session: Session, trap: Trap) -> None:
    world = World(seed=1)
    now = world.settlements[5]
    neighbour: Payment = world.pay(now)
    world.settle(neighbour, now)  # So the settlement being checked has a date.
    case = report(world, now, trap(world, now))
    session.add_all(world.payments)
    session.flush()
    session.add_all([*world.refunds, *world.lines, *world.entries, case])
    session.flush()

    assert explain(Toolbox(session.connection()), case.id) is None
