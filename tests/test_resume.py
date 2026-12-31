"""A scoring run that needs more than one day of free requests."""

from pathlib import Path

import pytest
from pydantic import TypeAdapter

from oppslab.rulebook import Choice
from oppslab.scoring import DisputeResult
from shortstop.causes import Cause
from shortstop.investigator import OutOfQuotaError
from shortstop.resume import Progress, UnfinishedError, progress_file, score_all
from shortstop.scoring import Attempt, Result

NAMES = [f"case_{n}" for n in range(6)]


def result(name: str, stop_reason: str = "answered") -> Result:
    return Result(
        case_id=name,
        variant="some_kind",
        expected=frozenset({Cause.PAID_TWICE, Cause.FEE_DEDUCTED}),
        rules=None,
        agent=Attempt(frozenset({Cause.UNKNOWN}), stop_reason, "why | “so”", 12, 34),
    )


def reached(row: Result) -> bool:
    return row.agent.stop_reason != "model_error"


class Scorer:
    """Scores until something goes wrong, and remembers what it was asked."""

    def __init__(self, **trouble: Exception | str) -> None:
        self.trouble = trouble
        self.asked: list[str] = []

    def __call__(self, name: str) -> Result:
        self.asked.append(name)
        wrong = self.trouble.get(name)
        if isinstance(wrong, Exception):
            raise wrong
        return result(name, wrong or "answered")


@pytest.fixture
def progress(tmp_path: Path) -> Progress[Result]:
    return Progress(tmp_path / "deep" / "run.jsonl", Result)


def run(scorer: Scorer, progress: Progress[Result] | None) -> list[Result]:
    return score_all(NAMES, scorer, reached, progress, workers=1)


def test_it_goes_on_where_the_quota_ran_out(progress: Progress[Result]) -> None:
    today = Scorer(case_2=OutOfQuotaError("Used up."))
    with pytest.raises(UnfinishedError, match="Used up. 2 of 6 are done and saved"):
        run(today, progress)

    tomorrow = Scorer()
    rows = run(tomorrow, progress)

    assert today.asked == NAMES[:3]
    assert tomorrow.asked == NAMES[2:]
    assert rows == [result(name) for name in NAMES]


def test_a_case_that_never_reached_the_model_is_not_a_result(
    progress: Progress[Result],
) -> None:
    with pytest.raises(UnfinishedError, match="5 of 6"):
        run(Scorer(case_4="model_error"), progress)

    again = Scorer()
    run(again, progress)

    assert again.asked == ["case_4"]


def test_it_gives_up_when_the_model_is_down(progress: Progress[Result]) -> None:
    down = Scorer(**dict.fromkeys(NAMES[1:], "model_error"))

    with pytest.raises(UnfinishedError, match="1 of 6"):
        run(down, progress)

    assert down.asked == NAMES[:4]


def test_two_failures_apart_do_not_mean_that_it_is_down(
    progress: Progress[Result],
) -> None:
    shaky = Scorer(case_0="model_error", case_1="model_error", case_3="model_error")

    with pytest.raises(UnfinishedError, match="3 of 6"):
        run(shaky, progress)

    assert shaky.asked == NAMES


def test_a_bug_is_not_mistaken_for_a_used_up_quota(progress: Progress[Result]) -> None:
    with pytest.raises(ZeroDivisionError):
        run(Scorer(case_1=ZeroDivisionError()), progress)


def test_without_progress_every_row_is_returned() -> None:
    rows = run(Scorer(case_1="model_error"), None)

    assert [row.agent.stop_reason for row in rows].count("model_error") == 1


def test_clearing_forgets_everything(progress: Progress[Result]) -> None:
    run(Scorer(), progress)
    progress.clear()
    progress.clear()

    again = Scorer()
    run(again, progress)

    assert again.asked == NAMES


def test_runs_with_other_settings_never_mix() -> None:
    one = progress_file("scores-practice", "gemini-3.5-flash-lite", "medium", "prompt3")
    two = progress_file("scores-practice", "gemini-3.5-flash-lite", "high", "prompt3")

    claude = progress_file("scores-practice", "haiku, run through Claude Code", "low")
    assert one != two
    assert claude.name == "scores-practice-haiku-run-through-Claude-Code-low.jsonl"
    assert one.name == "scores-practice-gemini-3.5-flash-lite-medium-prompt3.jsonl"


def test_a_disputes_result_survives_being_saved(tmp_path: Path) -> None:
    row = DisputeResult(
        dispute_id="disp_1",
        variant="k",
        expected=Choice.FIGHT,
        choice=None,
        stop_reason="no_answer",
        detail=None,
        replied=False,
        unproved_facts=0,
        late=False,
        cost_microusd=1,
        duration_ms=2,
    )
    progress = Progress(tmp_path / "d.jsonl", DisputeResult)

    progress.add("disp_1", row)

    assert progress.rows() == {"disp_1": row}
    assert TypeAdapter(DisputeResult).dump_python(row)["choice"] is None
