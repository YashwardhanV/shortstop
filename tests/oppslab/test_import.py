"""Reading disputes the way Razorpay sends them."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import empty_tables
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from oppslab.importer import import_disputes
from oppslab.models import Dispute, ProofRecord
from oppslab.rulebook import complaint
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
    empty_tables(engine)


def test_saves_the_five_disputes_of_a_test_account(
    engine: Engine, razorpay: Razorpay
) -> None:
    assert import_disputes(engine, razorpay) == 5

    with Session(engine) as session:
        dispute = session.get_one(Dispute, "disp_0")
    assert (dispute.payment_id, dispute.amount_paise) == ("pay_EsyWjHrfzb59eR", 10000)
    assert dispute.respond_by == datetime(2020, 5, 27, 18, 30, tzinfo=UTC)
    assert (dispute.reason_code, dispute.status) == ("pre_arbitration", "open")
    # This list doesn't say what the customer's complaint is.
    assert (dispute.network, dispute.gateway_code) == (None, None)
    assert dispute.customer_id is None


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


# --- The answers printed in Razorpay's API reference --------------------------------
# https://razorpay.com/docs/api/disputes/fetch-all and .../fetch, read by the other
# OppsLab session on 30 December 2026. Only the long `lifecycle` history was cut.

FIXTURES = Path(__file__).parents[1] / "fixtures"
LISTED = json.loads((FIXTURES / "razorpay_disputes.json").read_text())["items"]
WITH_REASON = json.loads((FIXTURES / "razorpay_dispute.json").read_text())


def test_reads_the_list_in_the_api_reference(
    engine: Engine, razorpay: Razorpay, fake: FakeRazorpay
) -> None:
    """There `amount_deducted` is missing when nothing was taken."""
    assert any("amount_deducted" not in item for item in LISTED)
    fake.disputes = LISTED

    assert import_disputes(engine, razorpay) == 5

    with Session(engine) as session:
        won = session.get_one(Dispute, "disp_U7AmYWJp7UD63e")
        taken = session.get_one(Dispute, "disp_U7TERxt1ydD3jn")
    assert (won.status, won.amount_paise, won.amount_deducted_paise) == (
        "won",
        50_000,
        0,
    )
    assert taken.amount_deducted_paise == 100


def test_the_network_and_its_code_are_saved_for_the_rulebook(
    engine: Engine, razorpay: Razorpay, fake: FakeRazorpay
) -> None:
    fake.disputes = [WITH_REASON]

    import_disputes(engine, razorpay)

    with Session(engine) as session:
        dispute = session.get_one(Dispute, WITH_REASON["id"])
    assert (dispute.network, dispute.gateway_code) == ("Discover", "AT")
    # No rule knows this network, so a person has to look at it.
    assert complaint(dispute) is None


def test_the_customer_comes_from_the_shops_own_record_of_the_payment(
    engine: Engine, razorpay: Razorpay, fake: FakeRazorpay
) -> None:
    fake.disputes = [WITH_REASON]
    with Session(engine) as session, session.begin():
        session.add(
            ProofRecord(
                id=WITH_REASON["payment_id"],
                customer_id="cust_asha",
                kind="payment",
                happened_at=datetime(2026, 11, 1, tzinfo=UTC),
                details={},
            )
        )

    import_disputes(engine, razorpay)

    with Session(engine) as session:
        assert session.get_one(Dispute, WITH_REASON["id"]).customer_id == "cust_asha"


def test_an_account_without_disputes_is_not_an_error(
    engine: Engine, razorpay: Razorpay, fake: FakeRazorpay
) -> None:
    fake.disputes = []

    assert import_disputes(engine, razorpay) == 0
