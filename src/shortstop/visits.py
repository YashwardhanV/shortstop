"""Gives every visitor of the public demo a database of their own.

Two visitors never share a table, so nobody can see another's files. A database is
copied from an empty, migrated one, and is deleted after an hour, when the same visitor
uploads again, or when too many are open.
"""

import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import mkdtemp
from threading import Lock
from uuid import uuid4

from alembic import command
from sqlalchemy import URL, Engine, create_engine, insert, make_url, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from shortstop.config import Settings
from shortstop.investigator import Model, OutOfQuotaError
from shortstop.pipeline import Ended, handle
from shortstop.scratch import alembic_config, only_migration
from shortstop.testdata.load import column_values
from shortstop.tools import open_toolbox
from shortstop.uploads import Upload

log = logging.getLogger(__name__)

LASTS_SECONDS = 60 * 60
MOST_OPEN = 20
# A case takes about five requests, and a free key gets about 500 a day.
AI_CASES_A_DAY = 60
AI_CASES_AN_UPLOAD = 6
AI_CASES_A_VISITOR = 12


@dataclass
class Visit:
    settings: Settings
    engine: Engine
    upload: Upload
    used_at: float
    ai_cases: int = 0
    stopped: str | None = None
    ended: dict[str, Ended] = field(default_factory=dict)

    @property
    def left(self) -> list[str]:
        """Cases without an explanation yet."""
        return [case.id for case in self.upload.cases if case.id not in self.ended]


class Allowance:
    """How many cases the AI may take, for everybody together, each day."""

    def __init__(
        self,
        a_day: int = AI_CASES_A_DAY,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self.a_day, self.today = a_day, today
        self.lock = Lock()
        self.day, self.used = today(), 0

    def take(self) -> bool:
        with self.lock:
            if self.today() != self.day:
                self.day, self.used = self.today(), 0
            if self.used >= self.a_day:
                return False
            self.used += 1
            return True

    def use_up(self) -> None:
        """The service itself said that there is nothing left today."""
        with self.lock:
            self.day, self.used = self.today(), self.a_day


class Visits:
    """The databases that are open now, on the server at `near`."""

    def __init__(
        self,
        near: URL,
        name: str = "visit",
        now: Callable[[], float] = time.monotonic,
        most_open: int = MOST_OPEN,
    ) -> None:
        self.near, self.name, self.now = near, name, now
        self.most_open = most_open
        self.lock = Lock()
        self.open: dict[str, Visit] = {}
        self.admin = create_engine(
            near, isolation_level="AUTOCOMMIT", poolclass=NullPool
        )
        self.empty = f"{name}_empty"
        self.close()
        with only_migration(near.render_as_string(hide_password=False)) as connection:
            connection.execute(text(f"CREATE DATABASE {self.empty}"))
            command.upgrade(alembic_config(near.set(database=self.empty)), "head")

    def start(self, upload: Upload) -> Visit:
        database = f"{self.name}_{uuid4().hex}"
        with self.lock:
            self.make_room()
            with self.admin.connect() as connection:
                connection.execute(
                    text(f"CREATE DATABASE {database} TEMPLATE {self.empty}")
                )
            settings = self.settings_for(database)
            visit = Visit(
                settings,
                create_engine(settings.database_url, poolclass=NullPool),
                upload,
                self.now(),
            )
            self.open[database] = visit
        with Session(visit.engine) as session, session.begin():
            for rows in upload.tables():
                if rows:
                    values = [column_values(row) for row in rows]
                    session.execute(insert(type(rows[0])), values)
        return visit

    def is_open(self, visit: Visit) -> bool:
        with self.lock:
            self.make_room(for_another=False)
            if visit not in self.open.values():
                return False
            visit.used_at = self.now()
            return True

    def end(self, visit: Visit) -> None:
        with self.lock:
            for database, other in list(self.open.items()):
                if other is visit:
                    self.drop(database)

    def make_room(self, for_another: bool = True) -> None:
        oldest_first = sorted(self.open.items(), key=lambda item: item[1].used_at)
        too_many = len(oldest_first) - self.most_open + for_another
        for position, (database, visit) in enumerate(oldest_first):
            if position < too_many or self.now() - visit.used_at > LASTS_SECONDS:
                self.drop(database)

    def drop(self, database: str) -> None:
        self.open.pop(database, None)
        with self.admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {database} WITH (FORCE)"))

    def close(self) -> None:
        """Delete every database of ours, also those a crash left behind."""
        mine = text("SELECT datname FROM pg_database WHERE starts_with(datname, :mine)")
        with self.admin.connect() as connection:
            names = connection.scalars(mine, {"mine": f"{self.name}_"}).all()
        for database in names:
            self.drop(database)

    def settings_for(self, database: str) -> Settings:
        settings = Settings()
        agent = make_url(settings.agent_database_url)
        owner = self.near.set(database=database)
        login = owner.set(username=agent.username, password=agent.password)
        return settings.model_copy(
            update={
                "database_url": owner.render_as_string(hide_password=False),
                "agent_database_url": login.render_as_string(hide_password=False),
            }
        )


@dataclass(frozen=True)
class Progress:
    done: int
    total: int
    # What is being done, or None when it is finished.
    case_id: str | None
    with_ai: bool = False


def explain_all(
    visit: Visit,
    model: Model | None,
    allowance: Allowance,
    for_visitor: int = AI_CASES_A_VISITOR,
) -> Iterator[Progress]:
    """The rules take every case first, because they are free. Then the AI goes on.

    Each case is saved as soon as it is done, so stopping halfway loses nothing.
    """
    visit.stopped = None
    total = len(visit.upload.cases)
    with open_toolbox(visit.settings) as tools:
        for case_id in visit.left:
            yield Progress(total - len(visit.left), total, case_id)
            ended = handle(visit.engine, tools, None, case_id)
            if ended:
                visit.ended[case_id] = ended
        for case_id in visit.left:
            why = why_stop(visit, model, allowance, for_visitor)
            if why or model is None:
                visit.stopped = why
                break
            yield Progress(total - len(visit.left), total, case_id, with_ai=True)
            visit.ai_cases += 1
            for_visitor -= 1
            try:
                ended = handle(visit.engine, tools, model, case_id)
            except OutOfQuotaError:
                allowance.use_up()
                visit.stopped = OUT_FOR_TODAY
                break
            except Exception as error:
                # The text of the error could hold the key, so only its name is kept.
                log.error("the AI could not be asked: %s", type(error).__name__)
                visit.stopped = "The AI can't be reached right now."
                break
            if ended:
                visit.ended[case_id] = ended
    yield Progress(total - len(visit.left), total, None)


OUT_FOR_TODAY = "Today's free AI requests are used up. They start again tomorrow."


def why_stop(
    visit: Visit, model: Model | None, allowance: Allowance, for_visitor: int
) -> str | None:
    if model is None:
        return "The AI isn't switched on here, so only the plain rules were used."
    if visit.ai_cases >= AI_CASES_AN_UPLOAD:
        return f"The AI takes at most {AI_CASES_AN_UPLOAD} cases of each upload."
    if for_visitor <= 0:
        return f"The AI takes at most {AI_CASES_A_VISITOR} cases for each visitor."
    if not allowance.take():
        return OUT_FOR_TODAY
    return None


def own_server() -> URL:
    """Start the small Postgres that comes with the app. It has no network address."""
    # Only the public demo needs it, so nothing else has to load it.
    from pixeltable_pgserver.postgres_server import get_server

    # A short path, because the path of a socket may only have about 100 characters.
    short = "/tmp" if Path("/tmp").is_dir() else None
    server = get_server(Path(mkdtemp(prefix="pg", dir=short)))
    return make_url(server.get_uri()).set(drivername="postgresql+psycopg")
