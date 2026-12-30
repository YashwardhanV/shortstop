"""A database that exists only while something is being tried out."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, make_url, text

ALEMBIC = Path("alembic.ini")


def alembic_config(url: URL) -> Config:
    config = Config(ALEMBIC)
    config.attributes["url"] = url
    return config


@contextmanager
def throwaway_database(near: str, name: str) -> Iterator[URL]:
    """Make an empty, migrated database beside the one at `near`, then delete it."""
    main = make_url(near)
    admin = create_engine(main, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        connection.execute(text(f"CREATE DATABASE {name}"))
    try:
        url = main.set(database=name)
        command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()
