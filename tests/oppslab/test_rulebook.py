"""The right rule for a dispute depends on the day it was raised."""

from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from oppslab.rulebook import (
    Proof,
    Reason,
    Rule,
    Rulebook,
    day_in_india,
    load_rulebook,
)

CHANGE = date(2026, 11, 25)
BOOK = load_rulebook()


@pytest.mark.parametrize("reason", list(Reason))
def test_a_upi_dispute_gets_the_rule_of_its_own_day(reason: Reason) -> None:
    before = BOOK.rule_for(reason, "upi", date(2026, 11, 24))
    after = BOOK.rule_for(reason, "upi", CHANGE)

    assert before != after
    assert before.until == after.since == CHANGE
    assert Proof.PAYMENT_RECEIPT not in before.needed
    assert Proof.PAYMENT_RECEIPT in after.needed


@pytest.mark.parametrize("reason", list(Reason))
def test_the_upi_change_does_not_touch_cards(reason: Reason) -> None:
    before = BOOK.rule_for(reason, "card", date(2026, 11, 24))

    assert before == BOOK.rule_for(reason, "card", CHANGE)


def test_the_day_changes_at_midnight_in_india() -> None:
    assert day_in_india(datetime(2026, 11, 24, 18, 29, tzinfo=UTC)) == date(
        2026, 11, 24
    )
    assert day_in_india(datetime(2026, 11, 24, 18, 30, tzinfo=UTC)) == CHANGE


def test_every_reason_asks_for_the_proof_in_the_plan() -> None:
    def all_proof(reason: Reason) -> set[Proof]:
        rule = BOOK.rule_for(reason, "card", CHANGE)
        return {*rule.needed, *rule.helpful}

    assert all_proof(Reason.GOODS_NOT_RECEIVED) == {
        Proof.DELIVERY,
        Proof.CHAT,
        Proof.POLICY,
    }
    assert all_proof(Reason.REFUND_NOT_PROCESSED) == {Proof.REFUND, Proof.BANK_ENTRY}
    assert all_proof(Reason.CHARGED_TWICE) == {Proof.AUTHORISATION, Proof.INVOICE}
    assert all_proof(Reason.NOT_RECOGNISED) == {
        Proof.AUTHORISATION,
        Proof.INVOICE,
        Proof.DELIVERY,
    }


def test_a_rule_that_nobody_has_confirmed_says_so() -> None:
    after = BOOK.rule_for(Reason.GOODS_NOT_RECEIVED, "upi", CHANGE)

    assert not after.confirmed
    assert after.source.startswith("https://")


def test_a_date_before_every_rule_is_an_error() -> None:
    with pytest.raises(LookupError, match="no rule"):
        BOOK.rule_for(Reason.CHARGED_TWICE, "upi", date(2001, 1, 1))


def rule(since: date, until: date | None) -> Rule:
    return Rule(
        reason=Reason.CHARGED_TWICE,
        method="upi",
        since=since,
        until=until,
        needed=[Proof.INVOICE],
        helpful=[],
        source="https://example.com",
        confirmed=True,
    )


@pytest.mark.parametrize(
    ("second_since", "problem"),
    [(date(2026, 1, 31), "overlap"), (date(2026, 2, 2), "gap")],
)
def test_rules_may_not_overlap_or_leave_a_gap(second_since: date, problem: str) -> None:
    first = rule(date(2026, 1, 1), date(2026, 2, 1))

    with pytest.raises(ValidationError, match=problem):
        Rulebook(version="1", rules=[first, rule(second_since, None)])


def test_the_newest_rule_has_no_end() -> None:
    with pytest.raises(ValidationError, match="last rule"):
        Rulebook(version="1", rules=[rule(date(2026, 1, 1), date(2026, 2, 1))])
