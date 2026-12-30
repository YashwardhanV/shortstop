"""Cases where a careless rule would be sure of the wrong answer.

The 100 generated cases contain none of these, so each one is built by hand.
"""

from datetime import timedelta

import pytest
from sqlalchemy.orm import Session
from worlds import file_for, new_start

from oppslab.models import Payment, Recommendation
from oppslab.rulebook import Reason
from oppslab.rules import recommend
from oppslab.testdata.recipes import charged_again, returned_in_time, second_order
from oppslab.testdata.words import LIKES_IT
from oppslab.testdata.world import Purchase, Start, World

FIGHT, ACCEPT, NEEDS_PROOF = Recommendation


@pytest.fixture
def world() -> World:
    return World(seed=7)


@pytest.fixture
def start(world: World) -> Start:
    return new_start(world, "RuPay")


@pytest.fixture
def bought(world: World, start: Start) -> Purchase:
    return world.buy(start.shopper, start.placed_at, start.network)


def answer(
    session: Session, world: World, payment: Payment, reason: Reason
) -> Recommendation | None:
    found = recommend(file_for(session, world, payment, reason), reason)
    return found.recommendation if found else None


# --- "It never arrived" -------------------------------------------------------------


def test_an_order_that_never_shipped_is_not_called_delivered(
    session: Session, world: World, bought: Purchase
) -> None:
    assert answer(session, world, bought.payment, Reason.GOODS_NOT_RECEIVED) is None


def test_a_parcel_sent_back_after_a_signature_is_not_a_delivery(
    session: Session, world: World, bought: Purchase
) -> None:
    delivery = world.deliver(bought.order)
    shipment = next(s for s in world.shipments if s.id == delivery.shipment_id)
    world._scan(
        shipment,
        "RETURNED_TO_SENDER",
        "560001",
        delivery.created_at + timedelta(days=2),
        "Refused by the neighbour who signed",
    )

    assert answer(session, world, bought.payment, Reason.GOODS_NOT_RECEIVED) == ACCEPT


def test_a_message_after_the_last_scan_is_left_for_a_reader(
    session: Session, world: World, bought: Purchase
) -> None:
    """The courier's scans stop at the van, but the customer may say it came."""
    world.send_out(bought.order)
    world.say(bought.order, 8, "CUSTOMER", LIKES_IT)

    assert answer(session, world, bought.payment, Reason.GOODS_NOT_RECEIVED) is None


# --- "I never got my refund" --------------------------------------------------------


def test_two_part_refunds_add_up(session: Session, world: World, start: Start) -> None:
    payment = returned_in_time(world, start).bought.payment
    half = payment.amount_paise // 2
    for amount in (half, payment.amount_paise - half):
        world.bank_line(world.refund(payment, day=14, amount=amount))

    assert answer(session, world, payment, Reason.REFUND_NOT_PROCESSED) == FIGHT


def test_a_refund_for_another_order_proves_nothing(
    session: Session, world: World, start: Start
) -> None:
    payment = returned_in_time(world, start).bought.payment
    earlier = min(world.payments, key=lambda p: p.created_at)
    world.bank_line(world.refund(earlier, day=14))

    assert answer(session, world, payment, Reason.REFUND_NOT_PROCESSED) == ACCEPT


def test_no_return_and_no_refund_is_left_for_a_reader(
    session: Session, world: World, bought: Purchase
) -> None:
    """Whether money is owed depends on what was promised in the chat."""
    world.deliver(bought.order)

    assert answer(session, world, bought.payment, Reason.REFUND_NOT_PROCESSED) is None


def test_a_return_still_on_its_way_is_not_yet_owed(
    session: Session, world: World, bought: Purchase
) -> None:
    world.deliver(bought.order)
    world.ship(bought.order, day=9, back=True)

    assert answer(session, world, bought.payment, Reason.REFUND_NOT_PROCESSED) is None


# --- "I was charged twice" ----------------------------------------------------------


def test_refunding_the_first_charge_also_settles_the_second(
    session: Session, world: World, start: Start
) -> None:
    """The customer disputes one charge, but the store gave back the other."""
    bought, extra = charged_again(world, start)
    world.bank_line(world.refund(bought.payment, day=8))

    assert answer(session, world, extra, Reason.CHARGED_TWICE) == FIGHT


def test_a_single_charge_is_left_for_a_reader(
    session: Session, world: World, bought: Purchase
) -> None:
    """The other payment may have been cash, which no record here shows."""
    world.deliver(bought.order)

    assert answer(session, world, bought.payment, Reason.CHARGED_TWICE) is None


def test_three_charges_are_left_for_a_reader(
    session: Session, world: World, start: Start
) -> None:
    bought, extra = charged_again(world, start)
    world.pay(bought.order, start.network, wait=900)

    assert answer(session, world, extra, Reason.CHARGED_TWICE) is None


def test_a_second_order_that_never_shipped_is_left_for_a_reader(
    session: Session, world: World, start: Start
) -> None:
    """It has an invoice and a log, but nothing shows that it was a real purchase."""
    _, payment, _ = second_order(world, start, shipped=False)
    world.invoice(payment)

    assert answer(session, world, payment, Reason.CHARGED_TWICE) is None


def test_two_invoices_on_one_order_are_left_for_a_reader(
    session: Session, world: World, start: Start
) -> None:
    """Two pieces, or one piece billed twice."""
    _, extra = charged_again(world, start)
    world.invoice(extra)

    assert answer(session, world, extra, Reason.CHARGED_TWICE) is None


# --- "That wasn't me" ---------------------------------------------------------------


def test_a_new_phone_with_a_correct_code_is_left_for_a_reader(
    session: Session, world: World, bought: Purchase
) -> None:
    """People do buy new phones."""
    bought.log.device_id = "device_brandnew000001"
    world.deliver(bought.order)

    assert answer(session, world, bought.payment, Reason.NOT_RECOGNISED) is None


def test_the_usual_phone_without_a_code_is_left_for_a_reader(
    session: Session, world: World, bought: Purchase
) -> None:
    bought.log.factor = "NONE"
    world.deliver(bought.order)

    assert answer(session, world, bought.payment, Reason.NOT_RECOGNISED) is None


def test_the_usual_phone_but_a_new_address_is_left_for_a_reader(
    session: Session, world: World, bought: Purchase
) -> None:
    """A gift, or a stolen phone."""
    bought.order.pincode = "110001"
    world.deliver(bought.order)

    assert answer(session, world, bought.payment, Reason.NOT_RECOGNISED) is None


def test_two_logs_for_one_payment_are_left_for_a_reader(
    session: Session, world: World, bought: Purchase
) -> None:
    world.log(bought.payment, device_id="device_x", city="Pune", result="DECLINED")
    world.deliver(bought.order)

    assert answer(session, world, bought.payment, Reason.NOT_RECOGNISED) is None
