"""The plain rules are only ever scored on practice disputes."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import empty_tables
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from oppslab.baseline import REPORT, Score, score_practice, write_report
from oppslab.rulebook import Choice, Reason
from oppslab.testdata import generate, load
from oppslab.tools import DisputeToolbox
from shortstop.config import Settings
from shortstop.tools import open_toolbox

FIGHT, ACCEPT = Choice.FIGHT, Choice.ACCEPT


@pytest.fixture(scope="module")
def score(engine: Engine, agent_settings: Settings) -> Iterator[Score]:
    """Scored the real way: records by the agent's login, answers by the owner's."""
    with Session(engine) as owner, owner.begin():
        load(owner, generate())
    with open_toolbox(agent_settings) as tools, Session(engine) as owner:
        result = score_practice(DisputeToolbox(tools.connection), owner)
    yield result
    empty_tables(engine)


def test_the_score_covers_exactly_the_30_practice_disputes(score: Score) -> None:
    assert score.counts.total() == 30


def test_the_saved_baseline_is_what_the_rules_score_now(score: Score) -> None:
    """If a rule changes, run `make baseline` and commit the new report."""
    saved = Path(__file__).parents[2] / REPORT

    assert saved.read_text() == write_report(score)


def test_a_wrong_answer_is_counted_as_wrong() -> None:
    score = Score()

    score.add(Reason.CHARGED_TWICE, ACCEPT, FIGHT)
    score.add(Reason.CHARGED_TWICE, FIGHT, ACCEPT)
    score.add(Reason.CHARGED_TWICE, FIGHT, FIGHT)
    score.add(Reason.NOT_RECOGNISED, FIGHT, None)

    assert [score.count(name) for name in ("right", "wrong", "left")] == [1, 2, 1]
    # Only the first of the two mistakes fights a customer who was right.
    assert score.fought_wrongly == 1
