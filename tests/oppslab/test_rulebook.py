from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from oppslab.rulebook import NoRuleError, Proof, Reason, Rulebook, load_rulebook

IST = timezone(timedelta(hours=5, minutes=30))
BOOK = load_rulebook()

# NPCI circular OC 240/2026-27 took effect in its dispute system on this day.
CHANGE = date(2026, 11, 25)


def raised(day: date, hour: int = 12, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)


def rule_values(**changes: object) -> dict[str, object]:
    values: dict[str, object] = {
        "id": "upi-1064",
        "network": "UPI",
        "code": "1064",
        "reason": "GOODS_NOT_RECEIVED",
        "title": "Goods/Services Not Received",
        "proof": ["DELIVERY_PROOF"],
        "valid_from": date(2026, 10, 1),
        "source": "https://example.com",
        "checked_against_original": True,
    }
    return values | changes


# --- Picking a rule by date ---------------------------------------------------------


def test_a_dispute_gets_the_rule_in_force_on_the_day_it_was_raised() -> None:
    before = BOOK.pick("UPI", "1063", raised(CHANGE - timedelta(days=1)))
    after = BOOK.pick("UPI", "1063", raised(CHANGE))

    assert before.id != after.id
    assert before.valid_to == CHANGE - timedelta(days=1)
    assert after.valid_from == CHANGE
    assert after.valid_to is None


def test_upi_code_1084_works_until_the_day_before_it_was_retired() -> None:
    rule = BOOK.pick("UPI", "1084", raised(CHANGE - timedelta(days=1), 23, 59))

    assert rule.reason == Reason.CHARGED_TWICE


def test_upi_code_1084_has_no_rule_once_retired() -> None:
    with pytest.raises(NoRuleError, match="UPI 1084 ended on 2026-11-24"):
        BOOK.pick("UPI", "1084", raised(CHANGE))


def test_the_change_applies_to_upi_only() -> None:
    assert BOOK.pick("RuPay", "1084", raised(CHANGE)).reason == Reason.CHARGED_TWICE


def test_the_day_is_the_day_in_india() -> None:
    """00:30 on 25 November in India is still 24 November in UTC."""
    half_past_midnight = datetime(2026, 11, 24, 19, 0, tzinfo=UTC)

    assert BOOK.pick("UPI", "1063", half_past_midnight).valid_from == CHANGE


def test_a_time_without_a_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        BOOK.pick("UPI", "1064", datetime(2026, 11, 25))


# --- When there is no rule ----------------------------------------------------------


def test_an_unknown_code_is_never_guessed() -> None:
    with pytest.raises(NoRuleError, match="no rule for UPI 9999"):
        BOOK.pick("UPI", "9999", raised(CHANGE))


def test_a_dispute_older_than_the_rulebook_has_no_rule() -> None:
    with pytest.raises(NoRuleError, match="UPI 1064 starts on 2026-10-01"):
        BOOK.pick("UPI", "1064", raised(date(2026, 9, 30)))


def test_razorpays_spelling_of_a_network_does_not_matter() -> None:
    """Its guide says Rupay and its API says Visa, so only the letters count."""
    assert BOOK.pick("Rupay", "1064", raised(CHANGE)) == BOOK.pick(
        "RUPAY", "1064", raised(CHANGE)
    )


# --- The rulebook itself ------------------------------------------------------------


@pytest.mark.parametrize("network", ["UPI", "RuPay", "Visa"])
def test_every_network_covers_all_four_reasons_on_both_sides(network: str) -> None:
    for day in (CHANGE - timedelta(days=1), CHANGE):
        in_force = {
            rule.reason
            for rule in BOOK.rules
            if rule.network == network and rule.covers(day)
        }
        assert in_force == set(Reason)


def test_refund_rules_ask_for_the_refund_and_the_matching_bank_statement() -> None:
    for rule in BOOK.rules:
        if rule.reason == Reason.REFUND_NOT_PROCESSED:
            assert {Proof.REFUND_RECORD, Proof.BANK_STATEMENT} <= set(rule.proof)


def test_no_rule_asks_for_a_payment_receipt() -> None:
    """An earlier version did, from 25 November. No source says that a merchant must."""
    assert not any("RECEIPT" in proof for rule in BOOK.rules for proof in rule.proof)


def test_a_dispute_without_a_code_has_no_rule() -> None:
    """Razorpay's list can leave the network and its code out."""
    with pytest.raises(NoRuleError, match="no network code"):
        BOOK.pick(None, None, raised(CHANGE))


def test_only_the_upi_change_is_unchecked() -> None:
    """NPCI's site refused the circular, so these two rest on news reports."""
    unchecked = {r.id for r in BOOK.rules if not r.checked_against_original}

    assert unchecked == {"upi-1063-v2", "upi-1084"}


def test_two_rules_for_one_code_may_not_overlap() -> None:
    first = rule_values(id="a", valid_to=date(2026, 11, 25))
    second = rule_values(id="b", network="upi", valid_from=date(2026, 11, 25))

    with pytest.raises(ValidationError, match="a and b overlap"):
        Rulebook.model_validate({"version": "1", "rules": [first, second]})


def test_a_rule_may_not_end_before_it_starts() -> None:
    with pytest.raises(ValidationError, match="ends before it starts"):
        Rulebook.model_validate(
            {"version": "1", "rules": [rule_values(valid_to=date(2026, 9, 30))]}
        )


def test_two_rules_may_not_share_an_id() -> None:
    rules = [rule_values(), rule_values(code="1061")]

    with pytest.raises(ValidationError, match="upi-1064 is used twice"):
        Rulebook.model_validate({"version": "1", "rules": rules})


def test_a_misspelled_setting_is_refused() -> None:
    """Otherwise "valid_too" would silently leave a rule in force for ever."""
    with pytest.raises(ValidationError, match="valid_too"):
        Rulebook.model_validate(
            {"version": "1", "rules": [rule_values(valid_too=date(2026, 12, 1))]}
        )
