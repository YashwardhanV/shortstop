"""Reading disputes the way Razorpay sends them."""

from datetime import UTC, datetime

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from oppslab.importer import import_disputes
from oppslab.models import Dispute
from shortstop.fake_razorpay import FAKE_KEY, FAKE_SECRET, FakeRazorpay
from shortstop.razorpay import ExecutorSettings, Razorpay, UnclearError

# Copied from Razorpay's SDK documentation, with a time that has not passed.
DOCUMENTED = {
    "id": "disp_Esz7KAitoYM7PJ",
    "entity": "dispute",
    "payment_id": "pay_EsyWjHrfzb59eR",
    "amount": 10000,
    "currency": "INR",
    "amount_deducted": 0,
    "reason_code": "pre_arbitration",
    "respond_by": 1590604200,
    "status": "open",
    "phase": "pre_arbitration",
    "created_at": 1590059211,
    "evidence": {"amount": 10000, "summary": None, "shipping_proof": None},
}


@pytest.fixture
def fake() -> FakeRazorpay:
    fake = FakeRazorpay({})
    fake.disputes = [DOCUMENTED | {"id": f"disp_{n}"} for n in range(5)]
    return fake


@pytest.fixture
def razorpay(fake: FakeRazorpay) -> Razorpay:
    settings = ExecutorSettings(
        razorpay_key_id=FAKE_KEY, razorpay_key_secret=SecretStr(FAKE_SECRET)
    )
    return Razorpay(settings, transport=fake.transport())


@pytest.fixture(autouse=True)
def clean_up(engine: Engine) -> object:
    yield
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE answers.dispute_answer, oppslab.proof_record, oppslab.dispute"
            )
        )


def test_saves_the_five_disputes_of_a_test_account(
    engine: Engine, razorpay: Razorpay
) -> None:
    assert import_disputes(engine, razorpay) == 5

    with Session(engine) as session:
        dispute = session.get_one(Dispute, "disp_0")
    assert (dispute.payment_id, dispute.amount_paise) == ("pay_EsyWjHrfzb59eR", 10000)
    assert dispute.respond_by == datetime(2020, 5, 27, 18, 30, tzinfo=UTC)
    assert (dispute.reason_code, dispute.status) == ("pre_arbitration", "open")
    # Razorpay's test codes don't say what the customer's complaint is.
    assert dispute.reason is None


def test_importing_again_updates_instead_of_adding(
    engine: Engine, razorpay: Razorpay, fake: FakeRazorpay
) -> None:
    import_disputes(engine, razorpay)
    fake.disputes[0] = fake.disputes[0] | {"status": "under_review"}

    assert import_disputes(engine, razorpay) == 5

    with Session(engine) as session:
        assert len(session.scalars(select(Dispute)).all()) == 5
        assert session.get_one(Dispute, "disp_0").status == "under_review"


def test_a_reply_that_makes_no_sense_saves_nothing(
    engine: Engine, razorpay: Razorpay, fake: FakeRazorpay
) -> None:
    fake.disputes[3] = {"id": "disp_3"}

    with pytest.raises(UnclearError):
        import_disputes(engine, razorpay)

    with Session(engine) as session:
        assert session.scalars(select(Dispute)).all() == []
