from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session
from test_schema import PRIVATE_TABLES

from oppslab.models import Base, Dispute, DisputeAnswer
from oppslab.testdata.generator import SEED, generate
from oppslab.testdata.load import AlreadyLoadedError, load


@pytest.fixture
def loaded(engine: Engine) -> Iterator[None]:
    """The 100 cases, committed so that the agent's separate login can see them."""
    with Session(engine) as session, session.begin():
        load(session, generate(SEED))
    yield
    tables = ", ".join(str(table) for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables}"))


def test_loads_every_record(session: Session) -> None:
    load(session, generate(SEED))

    for table in Base.metadata.sorted_tables:
        if table.name in PRIVATE_TABLES:
            continue  # Filled by the agent, not by the test data.
        assert session.scalar(select(func.count()).select_from(table)), table.name
    for model in (Dispute, DisputeAnswer):
        assert session.scalar(select(func.count()).select_from(model)) == 100


def test_refuses_to_load_on_top_of_an_existing_set(session: Session) -> None:
    load(session, generate(SEED))

    with pytest.raises(AlreadyLoadedError):
        load(session, generate(SEED + 1))


def test_leaves_razorpays_own_disputes_alone(session: Session) -> None:
    session.execute(
        text("""
            INSERT INTO dispute
                (id, payment_id, amount_paise, currency, amount_deducted_paise,
                 reason_code, status, phase, created_at, respond_by)
            VALUES ('disp_real', 'pay_real', 100, 'INR', 0,
                    'x', 'open', 'chargeback', now(), now())
        """)
    )

    load(session, generate(SEED))

    assert session.get(Dispute, "disp_real") is not None


@pytest.mark.usefixtures("loaded")
def test_the_agent_sees_the_cases_but_not_the_answers(agent_engine: Engine) -> None:
    with agent_engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM dispute")) == 100
        with pytest.raises(ProgrammingError, match="permission denied"):
            connection.execute(text("SELECT * FROM answers.dispute_answer"))
