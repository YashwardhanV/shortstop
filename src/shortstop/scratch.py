"""A database that exists only while something is being tried out."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Connection, Engine, create_engine, make_url, text
from sqlalchemy.pool import NullPool

from shortstop.config import Settings

ALEMBIC = Path("alembic.ini")
# Any number will do, as long as nothing else uses it.
MIGRATING = 20261231


def alembic_config(url: URL) -> Config:
    config = Config(ALEMBIC)
    config.attributes["url"] = url
    return config


@contextmanager
def only_migration(near: str) -> Iterator[Connection]:
    """Wait until no other test database is being migrated, and then keep it so.

    The migrations change the agent's login, which belongs to the whole server. Two at
    once make Postgres give up on one of them. The lock is taken in the database at
    `near`, because each database has locks of its own.
    """
    admin = create_engine(near, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin.connect() as connection:
        # Closing the connection lets go of the lock, also after an error.
        connection.execute(text(f"SELECT pg_advisory_lock({MIGRATING})"))
        yield connection


@contextmanager
def throwaway_database(near: str, name: str) -> Iterator[URL]:
    """Make an empty, migrated database beside the one at `near`, then delete it."""
    url = make_url(near).set(database=name)
    drop = text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    try:
        with only_migration(near) as connection:
            connection.execute(drop)
            connection.execute(text(f"CREATE DATABASE {name}"))
            command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        with only_migration(near) as connection:
            connection.execute(drop)


def settings_at(settings: Settings, url: URL) -> Settings:
    """The same settings, with both logins pointing at another database."""
    agent = make_url(settings.agent_database_url).set(database=url.database)
    return settings.model_copy(
        update={
            "database_url": url.render_as_string(hide_password=False),
            "agent_database_url": agent.render_as_string(hide_password=False),
        }
    )


def forget_proposals(engine: Engine) -> None:
    """Remove every run, proposal and decision, but keep the records and cases."""
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE investigation, proposal CASCADE"))
