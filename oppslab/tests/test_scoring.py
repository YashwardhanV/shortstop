"""The measures, worked out by hand on a few made-up results."""

from oppslab.models import Recommendation
from oppslab.scoring import Attempt, Result, Results, likely_range, write_report

FIGHT, ACCEPT, NEEDS_PROOF = Recommendation


def result(
    expected: Recommendation,
    agent: Recommendation | None,
    rules: Recommendation | None = None,
    **changes: object,
) -> Result:
    values: dict[str, object] = {
        "recommendation": agent,
        "stop_reason": "answered" if agent else "no_answer",
        "detail": None,
        "has_draft": agent == FIGHT,
        "draft_problem": None,
        "corrections": 0,
        "cost_microusd": 1_000,
        "duration_ms": 2_000,
    }
    attempt = Attempt(**(values | changes))  # type: ignore[arg-type]
    return Result(f"disp_{id(attempt)}", "some_kind", expected, rules, attempt)


def results(*rows: Result) -> Results:
    return Results(rows, "practice", "scripted", "1", "medium")


def test_right_answers_are_counted_out_of_all_cases() -> None:
    scored = results(
        result(FIGHT, FIGHT), result(ACCEPT, FIGHT), result(NEEDS_PROOF, None)
    )

    assert (scored.agent_only.right.count, scored.agent_only.right.total) == (1, 3)


def test_fighting_a_customer_who_was_right_is_counted_out_of_those_customers() -> None:
    scored = results(
        result(ACCEPT, FIGHT),
        result(ACCEPT, ACCEPT),
        result(NEEDS_PROOF, FIGHT),  # Wrong, but nobody knows the customer was right.
        result(FIGHT, FIGHT),
    )

    fought = scored.agent_only.fought_wrongly
    assert (fought.count, fought.total) == (1, 2)


def test_the_three_versions() -> None:
    scored = results(
        result(FIGHT, FIGHT, rules=ACCEPT),
        result(ACCEPT, FIGHT, rules=ACCEPT),
        result(FIGHT, FIGHT, rules=None),
    )

    assert scored.rules_only.right.count == 1
    assert scored.agent_only.right.count == 2
    # The rules answer first here, so their mistakes stay.
    assert scored.together.right.count == 2


def test_the_report_says_when_the_agent_does_not_beat_the_rules() -> None:
    report = write_report(results(result(FIGHT, None, rules=FIGHT)))

    assert "did not beat the rules" in report


def test_the_report_says_when_targets_are_missed() -> None:
    report = write_report(results(result(ACCEPT, FIGHT), result(FIGHT, FIGHT)))

    assert "| Right recommendation | 1 of 2" in report
    assert report.count("**No**") == 2


def test_the_report_lists_failures_and_lost_drafts() -> None:
    report = write_report(
        results(
            result(ACCEPT, FIGHT),
            result(FIGHT, None, stop_reason="rejected", detail="x | y\nz"),
            result(FIGHT, FIGHT, has_draft=False, draft_problem="rejected: ₹1"),
        )
    )

    assert "Said FIGHT" in report
    assert "x / y z" in report  # The model's text must not break the table.
    assert "1 of 2" in report  # Two said FIGHT, and one has a usable draft.


def test_cases_lost_to_a_busy_service_are_pointed_out() -> None:
    report = write_report(results(result(FIGHT, None, stop_reason="model_error")))

    assert "1 case could not be scored fairly" in report


def test_the_likely_range_matches_known_values() -> None:
    assert likely_range(120, 140) == (79, 91)
    assert likely_range(25, 30) == (66, 93)
