"""The four measures, on results where the right numbers are easy to count."""

from pathlib import Path

import pytest

from oppslab.rulebook import Choice
from oppslab.scoring import DisputeResult, DisputeResults, write_report
from shortstop.score_run import AlreadyScoredError, report_path

FIGHT, ACCEPT, MORE = Choice.FIGHT, Choice.ACCEPT, Choice.MORE_PROOF


def result(
    expected: Choice,
    choice: Choice | None,
    *,
    name: str = "disp_1",
    stop_reason: str = "decided",
    detail: str | None = None,
    replied: bool = False,
    unproved: int = 0,
    late: bool = False,
) -> DisputeResult:
    return DisputeResult(
        dispute_id=name,
        variant="some_kind",
        expected=expected,
        choice=choice,
        stop_reason=stop_reason,
        detail=detail,
        replied=replied,
        unproved_facts=unproved,
        late=late,
        cost_microusd=1_000,
        duration_ms=4_000,
    )


def results(*rows: DisputeResult) -> DisputeResults:
    return DisputeResults(rows, "practice", "m", "1", "1", "medium")


def test_counts_right_advice_and_no_advice_is_not_right() -> None:
    scored = results(
        result(FIGHT, FIGHT),
        result(ACCEPT, MORE),
        result(MORE, None),
        result(MORE, MORE),
    )

    assert (scored.right.count, scored.right.total) == (2, 4)


def test_fighting_a_customer_who_is_right_is_counted_among_those_customers() -> None:
    scored = results(
        result(ACCEPT, FIGHT),
        result(ACCEPT, ACCEPT),
        result(MORE, FIGHT),
        result(FIGHT, FIGHT),
    )

    assert (scored.unfair.count, scored.unfair.total) == (1, 2)


def test_giving_up_when_the_merchant_is_right_is_counted_too() -> None:
    scored = results(result(FIGHT, ACCEPT), result(FIGHT, MORE), result(FIGHT, FIGHT))

    assert (scored.gave_up.count, scored.gave_up.total) == (1, 3)


@pytest.mark.parametrize(
    ("spoiled", "met"),
    [
        (result(FIGHT, FIGHT), True),
        (result(FIGHT, FIGHT, replied=True, unproved=1), False),
        (result(FIGHT, FIGHT, late=True), False),
        (result(ACCEPT, FIGHT), False),
    ],
)
def test_the_targets_need_all_four_measures(spoiled: DisputeResult, met: bool) -> None:
    good = [result(FIGHT, FIGHT)] * 8 + [result(ACCEPT, ACCEPT)] * 4

    assert results(*good, spoiled).targets_met is met


def test_the_report_shows_the_measures_and_every_failure() -> None:
    report = write_report(
        results(
            *[result(FIGHT, FIGHT, name="disp_fine")] * 15,
            *[
                result(
                    FIGHT,
                    None,
                    name="disp_bad",
                    stop_reason="rejected",
                    detail="not one | of ![the](records)",
                )
            ]
            * 3,
            result(FIGHT, FIGHT, name="disp_words", stop_reason="reply_rejected"),
        )
    )

    assert "16 of 19 (84%)" in report
    assert "disp_fine" not in report
    assert "| disp_bad | some_kind | FIGHT | no advice |" in report
    assert "not one / of !(the)(records)" in report
    # The advice was right, but a person still has to write that reply.
    assert "1 reply was thrown out" in report


def test_a_report_says_when_it_was_run_through_claude_code() -> None:
    rows = (result(FIGHT, FIGHT),)
    claude = "claude-haiku-5-5, run through Claude Code"

    through = write_report(DisputeResults(rows, "practice", claude, "1", "1", "medium"))
    gemini = write_report(results(*rows))

    assert "**Run through Claude Code**" in through
    assert claude in through
    assert "Claude Code" not in gemini


def test_the_locked_disputes_have_their_own_reports(tmp_path: Path) -> None:
    path = report_path("locked", "v2.0", tmp_path, prefix="disputes")
    assert path.name == "disputes-v2.0.md"

    path.write_text("scores")

    with pytest.raises(AlreadyScoredError):
        report_path("locked", "v2.0", tmp_path, prefix="disputes")
    assert report_path("locked", "v2.0", tmp_path).name == "scores-v2.0.md"
