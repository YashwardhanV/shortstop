"""A whole scoring run over the practice disputes, with a scripted model."""

import re
from collections.abc import Iterator, Sequence
from threading import Lock
from typing import Any

import pytest
from conftest import empty_tables
from files import case_of, recommend, words_behind
from langchain_core.messages import AIMessage, BaseMessage
from scripted import ScriptedModel, call, move
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from oppslab.models import DisputeRunRecord
from oppslab.rulebook import Choice
from oppslab.score_run import score_disputes
from oppslab.testdata import DisputeData, generate, load
from shortstop.config import Settings


@pytest.fixture(scope="module")
def data(engine: Engine) -> Iterator[DisputeData]:
    data = generate()
    with Session(engine) as session, session.begin():
        load(session, data)
    yield data
    empty_tables(engine)


class KnowsTheAnswers(ScriptedModel):
    def __init__(self, data: DisputeData, always: Choice | None = None) -> None:
        super().__init__()
        self.answers = {answer.dispute_id: answer for answer in data.answers}
        self.files = {d.id: case_of(data, d) for d in data.disputes}
        self.always = always
        self.asked: list[str] = []
        self.lock = Lock()

    def reply(
        self, messages: Sequence[BaseMessage], tools: Sequence[Any], seconds: float
    ) -> AIMessage:
        found = re.search(r'"id": "(disp_\w+)"', messages[1].text)
        assert found
        answer = self.answers[found[1]]
        proof = answer.evidence_ids
        if len(messages) == 2:
            with self.lock:
                self.asked.append(answer.dispute_id)
            return move(call("CollectProof", evidence_ids=proof))
        if len(messages) == 4:
            choice = self.always or Choice(answer.choice)
            file = self.files[answer.dispute_id]
            words = None if self.always else words_behind(file, choice, proof)
            return recommend(choice, *proof, explained_by=words)
        fact = {"text": "The records show it.", "evidence_ids": proof[:2]}
        return move(call("DraftReply", sentences=[fact]))


def test_a_model_that_is_always_right_meets_every_target(
    agent_settings: Settings, data: DisputeData, engine: Engine
) -> None:
    model = KnowsTheAnswers(data)

    scored = score_disputes("practice", model, agent_settings, "medium")

    practice = {a.dispute_id for a in data.answers if a.split == "practice"}
    assert sorted(model.asked) == sorted(practice)
    assert (scored.right.count, scored.unfair.count, scored.late) == (30, 0, 0)
    assert scored.targets_met
    with Session(engine) as session:
        saved = session.scalars(select(DisputeRunRecord)).all()
    assert {record.dispute_id for record in saved} == practice
    fought = [record for record in saved if record.choice == "FIGHT"]
    assert all(record.reply and record.steps for record in fought)


def test_a_model_that_always_fights_is_stopped_by_code(
    agent_settings: Settings, data: DisputeData
) -> None:
    model = KnowsTheAnswers(data, always=Choice.FIGHT)

    scored = score_disputes("practice", model, agent_settings, "medium")

    # Only one kind gets past: the records look perfect, and the courier's own note says
    # that nobody was home. That one has to be read.
    fought = [row for row in scored.rows if row.choice == Choice.FIGHT]
    wrongly = {row.variant for row in fought if row.expected == Choice.ACCEPT}
    assert wrongly == {"note_contradicts_the_scan"}
    assert scored.unfair.total == 10
    assert not scored.targets_met
