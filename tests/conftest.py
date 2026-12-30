from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from shop import Shop
from sqlalchemy import URL, Connection, Engine, create_engine, make_url, text
from sqlalchemy.orm import Session

from shortstop.config import Settings
from shortstop.models import Base, GuardSwitch
from shortstop.testdata.generator import SEED, Dataset, generate
from shortstop.testdata.load import load
from shortstop.tools import Toolbox, open_toolbox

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


@pytest.fixture(scope="session")
def agent_settings(database_url: URL) -> Settings:
    """Settings whose agent login points at the test database."""
    agent_url = make_url(Settings().agent_database_url).set(
        database=database_url.database
    )
    return Settings(
        database_url=database_url.render_as_string(hide_password=False),
        agent_database_url=agent_url.render_as_string(hide_password=False),
    )


@pytest.fixture(scope="module")
def test_cases(engine: Engine) -> Iterator[Dataset]:
    """The 200 cases, committed so that the agent's separate login can see them."""
    data = generate(SEED)
    with Session(engine) as session, session.begin():
        load(session, data)
    yield data
    empty_tables(engine)


def empty_tables(engine: Engine) -> None:
    """Remove every row, and leave the guard's switch as a new database has it."""
    tables = ", ".join(
        str(table)
        for table in Base.metadata.sorted_tables
        if table.name != GuardSwitch.__tablename__
    )
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables}"))
        connection.execute(text("UPDATE guard_switch SET stopped = false"))


@pytest.fixture
def tools(agent_settings: Settings, test_cases: Dataset) -> Iterator[Toolbox]:
    with open_toolbox(agent_settings) as toolbox:
        yield toolbox


@pytest.fixture
def shop(engine: Engine) -> Iterator[Shop]:
    yield Shop(engine)
    empty_tables(engine)
