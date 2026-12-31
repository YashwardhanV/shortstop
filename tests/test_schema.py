import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import URL, Connection, Engine, inspect, text
from sqlalchemy.exc import ProgrammingError

from shortstop.config import Settings
from shortstop.models import Base
from shortstop.scratch import alembic_config, only_migration

MONEY_TABLES = [
    "payment",
    "refund",
    "settlement_line",
    "ledger_entry",
    "mismatch_case",
]


def test_migrations_build_exactly_what_the_models_describe(
    connection: Connection,
) -> None:
    context = MigrationContext.configure(connection, opts={"include_schemas": True})

    assert compare_metadata(context, Base.metadata) == []


def test_migrations_can_be_undone_and_run_again(
    database_url: URL, engine: Engine
) -> None:
    config = alembic_config(database_url)

    with only_migration(Settings().database_url):
        command.downgrade(config, "base")
        assert inspect(engine).get_table_names() == ["alembic_version"]

        command.upgrade(config, "head")
    assert set(MONEY_TABLES) <= set(inspect(engine).get_table_names())


@pytest.mark.parametrize("table", MONEY_TABLES)
def test_agent_can_read_the_money_records(agent_engine: Engine, table: str) -> None:
    with agent_engine.connect() as connection:
        assert connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0


@pytest.mark.parametrize("table", ["answer_key", "answer_component"])
def test_agent_cannot_read_the_answer_key(agent_engine: Engine, table: str) -> None:
    with (
        agent_engine.connect() as connection,
        pytest.raises(ProgrammingError, match="permission denied for schema answers"),
    ):
        connection.execute(text(f"SELECT * FROM answers.{table}"))


@pytest.mark.parametrize("table", MONEY_TABLES)
def test_agent_has_no_write_permission(agent_engine: Engine, table: str) -> None:
    # Turn off the read-only default first: the grants alone must stop the write.
    with agent_engine.connect() as connection:
        connection.execute(text("SET TRANSACTION READ WRITE"))
        with pytest.raises(ProgrammingError, match="permission denied for table"):
            connection.execute(text(f"DELETE FROM {table}"))


@pytest.mark.parametrize(
    "table",
    [
        table.name
        for table in Base.metadata.sorted_tables
        if table.schema is None and table.name not in MONEY_TABLES
    ],
)
def test_agent_cannot_see_runs_proposals_or_the_guard(
    agent_engine: Engine, table: str
) -> None:
    with (
        agent_engine.connect() as connection,
        pytest.raises(ProgrammingError, match="permission denied for table"),
    ):
        connection.execute(text(f"SELECT * FROM {table}"))
