"""A whole scoring run, with a scripted model in Claude's place."""

import re
from collections.abc import Sequence
from pathlib import Path
from threading import Lock
from typing import Any

import pytest
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.messages import AIMessage, BaseMessage
from scripted import ScriptedModel, answer
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from test_investigator import Case

from shortstop.config import Settings
from shortstop.models import InvestigationRecord
from shortstop.score_run import (
    AlreadyScoredError,
    investigate_patiently,
    report_path,
    score_split,
)
from shortstop.scoring import Results
from shortstop.testdata.generator import Dataset
from shortstop.tools import open_toolbox


class KnowsTheAnswers(ScriptedModel):
    """Looks everything up, then gives the right answer from the key."""

    def __init__(self, data: Dataset) -> None:
        super().__init__()
        self.data = data
        self.asked: list[str] = []
        self.lock = Lock()

    def reply(
        self, messages: Sequence[BaseMessage], tools: Sequence[Any], seconds: float
    ) -> AIMessage:
        found = re.search(r'"id":"(case_\w+)"', messages[1].text)
        assert found
        case = Case(self.data, found[1])
        if len(messages) == 2:
            with self.lock:
                self.asked.append(case.id)
            return case.look_at_everything()
        return answer(*((part.cause, part.evidence_ids) for part in case.parts))


@pytest.fixture(scope="module")
def perfect(
    agent_settings: Settings, test_cases: Dataset
) -> tuple[KnowsTheAnswers, Results]:
    """One run over the practice cases by a model that is always right."""
    model = KnowsTheAnswers(test_cases)
    return model, score_split("practice", model, agent_settings, effort="low")


def test_scores_every_practice_case_once_and_no_locked_one(
    perfect: tuple[KnowsTheAnswers, Results], test_cases: Dataset
) -> None:
    model, scored = perfect

    practice = {key.case_id for key in test_cases.answers if key.split == "practice"}
    assert sorted(model.asked) == sorted(practice)
    assert scored.agent_only.right.count == scored.together.right.count == 60
    assert scored.agent_beats_rules and scored.targets_met


def test_the_rules_score_matches_their_saved_baseline(
    perfect: tuple[KnowsTheAnswers, Results],
) -> None:
    _, scored = perfect

    answered = [row for row in scored.rows if row.rules is not None]
    assert len(answered) == 17
    # The 7 UNKNOWN cases are also right, because the rules say nothing about them.
    assert scored.rules_only.right.count == 24
    assert scored.reached.right.total == 43


def test_every_run_is_saved(
    perfect: tuple[KnowsTheAnswers, Results], engine: Engine
) -> None:
    _, scored = perfect

    with Session(engine) as owner:
        saved = set(owner.scalars(select(InvestigationRecord.case_id)))
    assert saved == {row.case_id for row in scored.rows}


def test_a_busy_service_is_tried_again(
    agent_settings: Settings, test_cases: Dataset
) -> None:
    class BusyAtFirst(KnowsTheAnswers):
        def reply(
            self, messages: Sequence[BaseMessage], tools: Sequence[Any], seconds: float
        ) -> AIMessage:
            reply = super().reply(messages, tools, seconds)
            if len(messages) == 2 and len(set(self.asked)) == len(self.asked):
                raise ModelRateLimitError("busy")
            return reply

    waits: list[float] = []

    scored = score_split(
        "practice",
        BusyAtFirst(test_cases),
        agent_settings,
        "low",
        wait=waits.append,
        workers=1,
    )

    assert scored.agent_only.right.count == 60
    assert waits


def test_the_cost_includes_tries_that_failed(
    agent_settings: Settings, test_cases: Dataset
) -> None:
    case = next(Case(test_cases, a.case_id) for a in test_cases.answers)
    model = ScriptedModel(
        case.look_at_everything(), ModelRateLimitError("busy"), answer()
    )

    with open_toolbox(agent_settings) as tools:
        run = investigate_patiently(case.id, model, tools, wait=lambda _: None)

    assert run.stop_reason == "answered"
    assert run.cost_microusd == 450  # 225 for the lost try and 225 for this one.


def test_a_mistake_in_the_program_stops_the_scoring(
    agent_settings: Settings, test_cases: Dataset
) -> None:
    class Broken(KnowsTheAnswers):
        def reply(
            self, messages: Sequence[BaseMessage], tools: Sequence[Any], seconds: float
        ) -> AIMessage:
            raise RuntimeError("a bug")

    with pytest.raises(RuntimeError, match="a bug"):
        score_split("practice", Broken(test_cases), agent_settings, "low")


# --- The locked cases are scored once per release -----------------------------------


def test_a_release_can_only_be_scored_once(tmp_path: Path) -> None:
    path = report_path("locked", "v0.1", tmp_path)
    assert path.name == "scores-v0.1.md"

    path.write_text("the scores")

    with pytest.raises(AlreadyScoredError, match="v0.1"):
        report_path("locked", "v0.1", tmp_path)


def test_practice_can_be_scored_again_and_again(tmp_path: Path) -> None:
    path = report_path("practice", None, tmp_path)
    path.write_text("old scores")

    assert report_path("practice", None, tmp_path) == path


@pytest.mark.parametrize("release", [None, "", "final", "../v1.0"])
def test_locked_cases_need_a_release_name(tmp_path: Path, release: str | None) -> None:
    with pytest.raises(ValueError, match="release like v0.1"):
        report_path("locked", release, tmp_path)
