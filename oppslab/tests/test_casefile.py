import pytest
from sqlalchemy.orm import Session
from worlds import file_for, new_start, play

from oppslab.casefile import NotOnFileError, open_records, read_case
from oppslab.config import Settings
from oppslab.rulebook import Reason
from oppslab.testdata.recipes import refund_on_the_statement
from oppslab.testdata.world import World


def test_a_case_file_holds_everything_about_the_disputed_order(
    session: Session,
) -> None:
    file = play(session, refund_on_the_statement, Reason.REFUND_NOT_PROCESSED)

    assert file.payment.id == file.dispute.payment_id
    assert file.order.id == file.payment.order_id
    assert len(file.earlier_payments) == 2
    assert len(file.events("TO_CUSTOMER")) == 4
    assert len(file.events("RETURN")) == 2
    (refund,) = file.refunds
    assert [x.bank_reference for x in file.statement_lines] == [refund.bank_reference]


def test_another_customers_records_are_left_out(session: Session) -> None:
    world = World(seed=7)
    start = new_start(world)
    mine = world.buy(start.shopper, start.placed_at, "UPI")
    world.deliver(mine.order)
    other = world.buy(world.shoppers[1], start.placed_at, "UPI")

    file = file_for(session, world, mine.payment, Reason.GOODS_NOT_RECEIVED)

    assert mine.invoice.id in file.records
    assert {other.payment.id, other.invoice.id, other.order.id}.isdisjoint(file.records)


def test_an_unknown_dispute_is_an_error(session: Session) -> None:
    with pytest.raises(NotOnFileError, match="disp_missing"):
        read_case(session, "disp_missing")


def test_a_dispute_about_someone_elses_payment_is_an_error(session: Session) -> None:
    """Razorpay's own test disputes are about payments this store never took."""
    file = play(session, refund_on_the_statement, Reason.REFUND_NOT_PROCESSED)
    file.dispute.payment_id = "pay_elsewhere"
    session.flush()

    with pytest.raises(NotOnFileError, match="pay_elsewhere"):
        read_case(session, file.dispute.id)


def test_reading_refuses_a_login_that_can_see_the_answers(
    agent_settings: Settings,
) -> None:
    owner = agent_settings.model_copy(
        update={"agent_database_url": agent_settings.database_url}
    )

    with pytest.raises(PermissionError, match="answers"), open_records(owner):
        pass


def test_the_agents_own_login_is_accepted(agent_settings: Settings) -> None:
    with open_records(agent_settings) as records:
        assert records.is_active
