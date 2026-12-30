"""Answers whose records are real and whose amounts fit, but which are still wrong.

The generated cases contain none of these, so each one is built by hand.
"""

from collections.abc import Callable

import pytest
from scripted import ScriptedModel, answer, call, move
from sqlalchemy.orm import Session
from worlds import toolbox_for

from shortstop.investigator import investigate
from shortstop.models import Payment
from shortstop.testdata.generator import Outcome, Settlement, World, report

type Claim = tuple[str, list[str]]
type Trap = Callable[[World, Settlement], tuple[Outcome, list[Payment], Claim]]


def settled_earlier_and_not_later(
    world: World, now: Settlement
) -> tuple[Outcome, list[Payment], Claim]:
    payment = world.pay(now)
    line = world.settle(payment, world.settlements[0])
    world.book(payment, fee=line.fee)
    outcome = Outcome(payment, [], in_gateway=False)
    return outcome, [payment], ("SETTLED_LATER", [line.id])


def two_orders_and_not_one_paid_twice(
    world: World, now: Settlement
) -> tuple[Outcome, list[Payment], Claim]:
    first = world.pay(now)
    world.book(first, fee=world.settle(first, now).fee)
    second = world.pay_again(first, same_order=False)
    line = world.settle(second, now)
    outcome = Outcome(second, [], in_ledger=False)
    return outcome, [first, second], ("PAID_TWICE", [first.id, second.id, line.id])


def similar_reference_belongs_to_another_payment(
    world: World, now: Settlement
) -> tuple[Outcome, list[Payment], Claim]:
    payment = world.pay(now)
    line = world.settle(payment, now)
    other = world.pay_again(payment, same_order=False)
    other.id = payment.id[:-1] + ("a" if payment.id[-1] != "a" else "b")
    entries = world.book(other, fee=line.fee)
    outcome = Outcome(payment, [], in_ledger=False)
    return outcome, [payment], ("WRONG_REFERENCE", [entry.id for entry in entries])


def refund_from_another_settlement(
    world: World, now: Settlement
) -> tuple[Outcome, list[Payment], Claim]:
    payment = world.pay(now)
    world.book(payment, fee=world.settle(payment, now).fee)
    refund = world.refund(payment, 5_000, world.after(now))
    world.deduct(payment, 5_000, now, dispute=False)
    return Outcome(payment, []), [payment], ("REFUND_NETTED", [refund.id])


def dispute_from_another_settlement(
    world: World, now: Settlement
) -> tuple[Outcome, list[Payment], Claim]:
    payment = world.pay(now)
    world.book(payment, fee=world.settle(payment, now).fee)
    dispute = world.deduct(payment, 5_000, world.after(now), dispute=True)
    world.deduct(payment, 5_000, now, dispute=False)
    return Outcome(payment, []), [payment], ("DISPUTE_DEDUCTED", [dispute.id])


@pytest.mark.parametrize(
    ("trap", "because"),
    [
        (settled_earlier_and_not_later, "not settled later"),
        (two_orders_and_not_one_paid_twice, "no second payment for the same order"),
        (similar_reference_belongs_to_another_payment, "no similar reference"),
        (refund_from_another_settlement, "no refund from this settlement"),
        (dispute_from_another_settlement, "no dispute from this settlement"),
    ],
)
def test_the_check_does_not_fall_for(
    session: Session, trap: Trap, because: str
) -> None:
    world = World(seed=1)
    now = world.settlements[5]
    world.settle(world.pay(now), now)  # So this settlement has a date.
    outcome, payments, claim = trap(world, now)
    case = report(world, now, outcome)
    tools = toolbox_for(session, world, case)
    look = [
        lookup
        for payment in payments
        for lookup in (
            call("get_payment", payment_or_order_id=payment.id),
            call("get_settlement_lines", payment_or_settlement_id=payment.id),
            call("find_ledger_entries", reference=payment.id),
            call("find_similar_references", reference=payment.id),
        )
    ]

    result = investigate(case.id, ScriptedModel(move(*look), answer(claim)), tools)

    assert result.stop_reason == "rejected"
    assert because in (result.detail or "")
