from collections.abc import Iterator, Sequence
from pathlib import Path
from threading import Lock

import pytest
from anthropic.types import MessageParam
from pydantic import BaseModel
from scripted import decision
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from oppslab.config import Settings
from oppslab.models import Base, ReviewRecord
from oppslab.reviewer import ModelBusyError, Price, Reply
from oppslab.score_run import AlreadyScoredError, report_path, score_split
from oppslab.testdata.generator import SEED, generate
from oppslab.testdata.load import load


class SaysAccept:
    """Accepts everything, and is busy the first `busy` times it is asked."""

    name = "says-accept"
    price = Price("1", "1")

    def __init__(self, busy: int = 0) -> None:
        self.busy = busy
        self.lock = Lock()

    def ask(
        self,
        system: str,
        messages: Sequence[MessageParam],
        answer: type[BaseModel],
        seconds: float,
    ) -> Reply:
        with self.lock:
            self.busy -= 1
            if self.busy >= 0:
                raise ModelBusyError("RateLimitError")
        payment_id = str(messages[0]["content"]).split('"payment_id": "')[1][:18]
        return decision("ACCEPT", [payment_id])


@pytest.fixture
def loaded(engine: Engine) -> Iterator[None]:
    with Session(engine) as owner, owner.begin():
        load(owner, generate(SEED))
    yield
    tables = ", ".join(str(table) for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables}"))


@pytest.mark.usefixtures("loaded")
def test_scores_every_practice_case_and_saves_each_run(
    agent_settings: Settings, engine: Engine
) -> None:
    waits: list[float] = []

    results = score_split(
        "practice", SaysAccept(busy=1), agent_settings, "medium", wait=waits.append
    )

    assert len(results.rows) == 30
    assert results.agent_only.right.count == 10  # The ten that should be accepted.
    assert results.agent_only.fought_wrongly.count == 0
    assert results.rules_only.right.count == 10
    assert waits == [10]
    with Session(engine) as owner:
        assert owner.scalar(select(func.count()).select_from(ReviewRecord)) == 30


@pytest.mark.usefixtures("loaded")
def test_gives_up_on_a_service_that_stays_busy(agent_settings: Settings) -> None:
    results = score_split(
        "practice",
        SaysAccept(busy=10_000),
        agent_settings,
        "medium",
        wait=lambda _: None,
    )

    assert {row.agent.stop_reason for row in results.rows} == {"model_error"}


def test_the_locked_cases_are_scored_once_per_release(tmp_path: Path) -> None:
    path = report_path("locked", "v2.0", tmp_path)
    path.write_text("scores")

    with pytest.raises(AlreadyScoredError, match="v2.0"):
        report_path("locked", "v2.0", tmp_path)


@pytest.mark.parametrize("release", [None, "", "latest", "../v1.0"])
def test_the_locked_cases_need_a_release(tmp_path: Path, release: str | None) -> None:
    with pytest.raises(ValueError, match="release"):
        report_path("locked", release, tmp_path)
