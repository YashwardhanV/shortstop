import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from conftest import alembic_config
from sqlalchemy import URL, Connection, Engine, inspect, text
from sqlalchemy.exc import ProgrammingError

from oppslab.models import Base

RECORD_TABLES = [
    "customer",
    "customer_order",
    "payment",
    "authorisation",
    "invoice",
    "refund",
    "statement_line",
    "shipment",
    "courier_event",
    "chat_message",
    "store_policy",
    "dispute",
]
# The agent's own past answers. It works on each dispute afresh.
PRIVATE_TABLES = ["review", "review_reply"]


def test_migrations_build_exactly_what_the_models_describe(
    connection: Connection,
) -> None:
    context = MigrationContext.configure(connection, opts={"include_schemas": True})

    assert compare_metadata(context, Base.metadata) == []


def test_migrations_can_be_undone_and_run_again(
    database_url: URL, engine: Engine
) -> None:
    config = alembic_config(database_url)

    command.downgrade(config, "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]

    command.upgrade(config, "head")
    assert set(RECORD_TABLES) <= set(inspect(engine).get_table_names())


def test_every_table_has_its_access_decided() -> None:
    """A new table must be added to one of the lists above."""
    readable = {t.name for t in Base.metadata.sorted_tables if t.schema != "answers"}

    assert readable == {*RECORD_TABLES, *PRIVATE_TABLES}


@pytest.mark.parametrize("table", PRIVATE_TABLES)
def test_agent_cannot_read_its_past_answers(agent_engine: Engine, table: str) -> None:
    with (
        agent_engine.connect() as connection,
        pytest.raises(ProgrammingError, match="permission denied for table"),
    ):
        connection.execute(text(f"SELECT * FROM {table}"))


@pytest.mark.parametrize("table", RECORD_TABLES)
def test_agent_can_read_the_records(agent_engine: Engine, table: str) -> None:
    with agent_engine.connect() as connection:
        assert connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_agent_cannot_read_the_answers(agent_engine: Engine) -> None:
    with (
        agent_engine.connect() as connection,
        pytest.raises(ProgrammingError, match="permission denied for schema answers"),
    ):
        connection.execute(text("SELECT * FROM answers.dispute_answer"))


@pytest.mark.parametrize("table", RECORD_TABLES)
def test_agent_has_no_write_permission(agent_engine: Engine, table: str) -> None:
    # Turn off the read-only default first: the grants alone must stop the write.
    with agent_engine.connect() as connection:
        connection.execute(text("SET TRANSACTION READ WRITE"))
        with pytest.raises(ProgrammingError, match="permission denied for table"):
            connection.execute(text(f"DELETE FROM {table}"))
