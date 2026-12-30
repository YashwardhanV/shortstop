"""The scorer, on hand-made results where the right numbers are easy to count."""

import pytest

from shortstop.causes import Cause
from shortstop.scoring import (
    Attempt,
    Result,
    Results,
    likely_range,
    write_report,
)

FEE = frozenset({Cause.FEE_DEDUCTED})
REFUND = frozenset({Cause.REFUND_NETTED})
BOTH = FEE | REFUND
UNKNOWN = frozenset({Cause.UNKNOWN})


def result(
    expected: frozenset[Cause],
    agent: frozenset[Cause],
    rules: frozenset[Cause] | None = None,
    *,
    name: str = "case_1",
    stop_reason: str = "answered",
    detail: str | None = None,
    cost: int = 1_000,
    ms: int = 5_000,
) -> Result:
    return Result(
        case_id=name,
        variant="some_recipe",
        expected=expected,
        rules=rules,
        agent=Attempt(agent, stop_reason, detail, cost, ms),
    )


def results(*rows: Result) -> Results:
    return Results(rows, split="practice", model="m", prompt_version="1", effort="low")


# --- The likely range ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("right", "total", "expected"),
    [(120, 140, (79, 91)), (0, 100, (0, 4)), (18, 18, (82, 100)), (15, 18, (61, 94))],
)
def test_the_likely_range_matches_known_values(
    right: int, total: int, expected: tuple[int, int]
) -> None:
    """120 of 140 is the example in the build plan. The others are Wilson's formula."""
    assert likely_range(right, total) == expected


# --- The three versions -------------------------------------------------------------


def test_rules_that_stay_silent_count_as_saying_unknown() -> None:
    scored = results(result(UNKNOWN, FEE), result(FEE, FEE))

    assert scored.rules_only.right.count == 1
    assert scored.rules_only.wrong.count == 0


def test_together_the_agent_only_gets_what_the_rules_leave() -> None:
    scored = results(
        result(FEE, REFUND, rules=FEE),  # The rules answer, so the agent isn't asked.
        result(REFUND, REFUND),
        result(FEE, UNKNOWN),
    )

    assert scored.agent_only.right.count == 1
    assert scored.together.right.count == 2
    assert scored.together.wrong.count == 0


def test_finding_one_of_two_causes_is_wrong() -> None:
    scored = results(result(BOTH, FEE))

    assert (scored.agent_only.right.count, scored.agent_only.wrong.count) == (0, 1)


def test_missing_a_cause_is_not_the_same_as_being_wrong() -> None:
    scored = results(result(FEE, UNKNOWN))

    assert (scored.agent_only.right.count, scored.agent_only.wrong.count) == (0, 0)


# --- The plan's measures ------------------------------------------------------------


def test_the_measures_use_only_cases_that_reach_the_agent() -> None:
    scored = results(
        result(FEE, REFUND, rules=FEE),
        result(REFUND, REFUND),
        result(BOTH, FEE),
        result(UNKNOWN, UNKNOWN),
        result(UNKNOWN, FEE),
    )

    assert (scored.reached.right.count, scored.reached.right.total) == (2, 4)
    assert (scored.reached.wrong.count, scored.reached.wrong.total) == (2, 4)
    assert (scored.reached.unknown.count, scored.reached.unknown.total) == (1, 2)


def test_targets_are_met_only_when_every_one_is() -> None:
    good = [result(FEE, FEE)] * 9 + [result(UNKNOWN, UNKNOWN)]
    one_wrong = [result(FEE, REFUND)]

    assert results(*good).targets_met
    assert not results(*good, *one_wrong).targets_met


@pytest.mark.parametrize(
    ("agent", "rules", "beats"),
    [(FEE, None, True), (UNKNOWN, None, False), (REFUND, FEE, False)],
)
def test_the_agent_beats_the_rules_only_by_adding_right_answers(
    agent: frozenset[Cause], rules: frozenset[Cause] | None, beats: bool
) -> None:
    assert results(result(FEE, agent, rules)).agent_beats_rules is beats


def test_more_right_answers_do_not_make_up_for_more_wrong_ones() -> None:
    scored = results(
        result(FEE, FEE), result(REFUND, REFUND), result(UNKNOWN, FEE), result(FEE, FEE)
    )

    # Three more right and one lost, but the rules alone were never wrong.
    assert scored.agent_beats_rules
    assert "but it also gave 1 wrong answer" in write_report(scored)


# --- The report ---------------------------------------------------------------------


def test_the_report_gives_each_score_with_its_range() -> None:
    report = write_report(results(*[result(FEE, FEE)] * 15, *[result(FEE, REFUND)] * 3))

    assert "15 of 18 (83%), likely 61% to 94%" in report


def test_the_report_lists_every_failure_and_why() -> None:
    report = write_report(
        results(
            result(FEE, FEE, name="case_fine"),
            result(BOTH, FEE, name="case_half"),
            result(
                FEE,
                UNKNOWN,
                name="case_rejected",
                stop_reason="rejected",
                detail="line_x did not come from a tool",
            ),
            result(FEE, UNKNOWN, name="case_gave_up"),
        )
    )

    assert "case_fine" not in report
    assert "| case_half | some_recipe | FEE_DEDUCTED, REFUND_NETTED |" in report
    assert "line_x did not come from a tool" in report
    assert "Said UNKNOWN when the records prove a cause" in report


def test_the_report_gives_cost_and_time_per_case() -> None:
    report = write_report(
        results(
            result(FEE, FEE, cost=1_000, ms=4_000),
            result(FEE, FEE, cost=3_000, ms=8_000),
        )
    )

    assert "$0.0020" in report
    assert "6.0 s" in report


def test_an_unreachable_model_is_reported_and_not_hidden() -> None:
    report = write_report(results(result(FEE, UNKNOWN, stop_reason="model_error")))

    assert "1 case could not be scored fairly" in report


def test_text_from_a_run_cannot_break_the_table() -> None:
    report = write_report(results(result(FEE, UNKNOWN, detail="a | b\nc")))

    assert "a / b c" in report


def test_text_from_a_run_cannot_add_a_link_or_a_picture() -> None:
    report = write_report(
        results(result(FEE, UNKNOWN, detail="![x](http://evil.example/p.png) <b>"))
    )

    assert "![" not in report
    assert "](http" not in report
    assert "<b>" not in report
