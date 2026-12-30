"""The rules are only ever tried on practice cases. The locked ones stay unseen."""

from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from shortstop.baseline import Score, score_practice_cases, write_report
from shortstop.causes import Cause, Part
from shortstop.rules import explain
from shortstop.testdata.generator import Dataset
from shortstop.tools import Toolbox

REPORT = Path(__file__).parents[1] / "reports" / "rules-baseline.md"

EASY = [
    "fee_not_booked",
    "fee_beside_booked_refund",
    "refund_not_booked",
    "in_next_settlement",
]


def practice_cases(data: Dataset, variant: str) -> list[str]:
    found = [
        answer.case_id
        for answer in data.answers
        if (answer.variant, answer.split) == (variant, "practice")
    ]
    assert found
    return found


def right_answer(data: Dataset, case_id: str) -> list[Part]:
    return [
        Part(Cause(part.cause), part.amount_paise, part.evidence_ids)
        for part in data.components
        if part.case_id == case_id
    ]


@pytest.mark.parametrize("variant", EASY)
def test_solves_the_easy_cases_with_the_right_amount_and_proof(
    tools: Toolbox, test_cases: Dataset, variant: str
) -> None:
    for case_id in practice_cases(test_cases, variant):
        assert explain(tools, case_id) == right_answer(test_cases, case_id)


def test_leaves_everything_else_for_the_agent(
    tools: Toolbox, test_cases: Dataset
) -> None:
    hard = {answer.variant for answer in test_cases.answers} - set(EASY)

    for variant in hard:
        for case_id in practice_cases(test_cases, variant):
            assert explain(tools, case_id) is None, variant


def test_a_missing_case_is_an_error(tools: Toolbox) -> None:
    with pytest.raises(LookupError, match="case_missing"):
        explain(tools, "case_missing")


@pytest.fixture
def score(tools: Toolbox, engine: Engine, test_cases: Dataset) -> Score:
    with Session(engine) as owner:
        return score_practice_cases(tools, owner)


def test_the_score_covers_exactly_the_60_practice_cases(score: Score) -> None:
    assert score.total == 60
    assert score.right + score.wrong + score.left == 60


def test_the_saved_baseline_is_what_the_rules_score_now(score: Score) -> None:
    """If a rule changes, run `make baseline` and commit the new report."""
    assert REPORT.read_text() == write_report(score)


def test_a_wrong_answer_is_counted_as_wrong() -> None:
    score = Score()

    score.add(Cause.UNKNOWN, {Cause.UNKNOWN}, [Part(Cause.FEE_DEDUCTED, 1, [])])
    score.add(Cause.REFUND_NETTED, {Cause.REFUND_NETTED}, None)
    # Finding one of two causes is not a right answer.
    score.add(
        Cause.REFUND_NETTED,
        {Cause.REFUND_NETTED, Cause.FEE_DEDUCTED},
        [Part(Cause.REFUND_NETTED, 1, [])],
    )
    score.add(
        Cause.FEE_DEDUCTED, {Cause.FEE_DEDUCTED}, [Part(Cause.FEE_DEDUCTED, 1, [])]
    )

    assert (score.right, score.wrong, score.left) == (1, 2, 1)
