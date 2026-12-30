from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Connection, Engine, create_engine, make_url, text
from sqlalchemy.orm import Session

from shortstop.config import Settings

TEST_DATABASE = "shortstop_test"


def alembic_config(url: URL) -> Config:
    config = Config("alembic.ini")
    config.attributes["url"] = url
    return config


@pytest.fixture(scope="session")
def database_url() -> Iterator[URL]:
    """A database that exists only for this test run, migrated from nothing."""
    main_url = make_url(Settings().database_url)
    admin = create_engine(main_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(
            text(f"DROP DATABASE IF EXISTS {TEST_DATABASE} WITH (FORCE)")
        )
        connection.execute(text(f"CREATE DATABASE {TEST_DATABASE}"))
    url = main_url.set(database=TEST_DATABASE)
    command.upgrade(alembic_config(url), "head")
    yield url
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE {TEST_DATABASE} WITH (FORCE)"))
    admin.dispose()


@pytest.fixture(scope="session")
def engine(database_url: URL) -> Iterator[Engine]:
    engine = create_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def connection(engine: Engine) -> Iterator[Connection]:
    """Everything a test writes is rolled back when it ends."""
    with engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


@pytest.fixture
def session(connection: Connection) -> Iterator[Session]:
    with Session(connection, join_transaction_mode="create_savepoint") as session:
        yield session


@pytest.fixture(scope="session")
def agent_engine(database_url: URL) -> Iterator[Engine]:
    """Logs in with the agent's own username and password."""
    agent_url = make_url(Settings().agent_database_url)
    engine = create_engine(agent_url.set(database=database_url.database))
    yield engine
    engine.dispose()
