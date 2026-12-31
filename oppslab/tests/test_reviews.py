"""Saving a review, and playing it back without a model."""

import pytest
from scripted import Move, ScriptedModel, decision, draft, stopped
from sqlalchemy import select
from sqlalchemy.orm import Session
from worlds import RAISED_AT, play

from oppslab.casefile import CaseFile
from oppslab.models import Recommendation, ReviewRecord
from oppslab.reviewer import ModelBusyError, Review, review
from oppslab.reviews import LockedCaseError, refuse_locked, replay, save
from oppslab.rulebook import Reason
from oppslab.testdata.generator import SEED, generate
from oppslab.testdata.load import load
from oppslab.testdata.recipes import customer_said_it_came

FIGHT = Recommendation.FIGHT


@pytest.fixture
def file(session: Session) -> CaseFile:
    return play(session, customer_said_it_came, Reason.GOODS_NOT_RECEIVED)


def scripts(file: CaseFile) -> dict[str, list[Move]]:
    ref = file.payment.id
    right = decision(FIGHT, [ref])
    good = draft(("The parcel was delivered.", ref))
    bad = draft(("It cost ₹1.23.", ref))
    return {
        "a clean run": [right, good],
        "a corrected draft": [right, bad, good],
        "a draft thrown away": [right, bad, bad],
        "a refusal": [stopped("refusal")],
        "a busy service": [ModelBusyError("RateLimitError")],
        "busy before the draft": [right, ModelBusyError("RateLimitError")],
    }


@pytest.mark.parametrize("name", range(6))
def test_a_saved_review_plays_back_the_same(
    session: Session, file: CaseFile, name: int
) -> None:
    moves = list(scripts(file).values())[name]
    result = review(file, RAISED_AT, ScriptedModel(*moves))

    review_id = save(session, result)
    session.expire_all()

    again = replay(session, review_id)
    assert without_replies(again) == without_replies(result)


def without_replies(result: Review) -> dict[str, object]:
    return {k: v for k, v in vars(result).items() if k != "replies"}


def test_the_draft_is_saved_with_its_evidence(session: Session, file: CaseFile) -> None:
    moves = scripts(file)["a clean run"]

    save(session, review(file, RAISED_AT, ScriptedModel(*moves)))

    record = session.scalars(select(ReviewRecord)).one()
    assert record.recommendation == FIGHT
    assert record.draft == {
        "sentences": [
            {"text": "The parcel was delivered.", "evidence_ids": [file.payment.id]}
        ]
    }


def test_a_locked_case_can_not_be_tried_one_at_a_time(session: Session) -> None:
    data = generate(SEED)
    load(session, data)
    by_split = {answer.split: answer.dispute_id for answer in data.answers}

    refuse_locked(session, by_split["practice"])
    with pytest.raises(LockedCaseError):
        refuse_locked(session, by_split["locked"])
