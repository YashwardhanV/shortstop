"""Every rule is tried just inside and just outside its limit."""

import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from pydantic import ValidationError
from shop import NOON, RUPEES, Shop
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from shortstop.guard import (
    POLICY_FILE,
    Outcome,
    Policy,
    Rule,
    decide,
    load_policy,
    set_switch,
)
from shortstop.models import GuardDecision, Proposal

ALLOW, HOLD, BLOCK = Outcome.ALLOW, Outcome.HOLD, Outcome.BLOCK


# --- 1. The kill switch -------------------------------------------------------------


def test_the_kill_switch_blocks_everything_until_it_is_released(shop: Shop) -> None:
    payment = shop.sell()

    set_switch(shop.engine, stopped=True, reason="odd refunds", by="tester")
    stopped = shop.refund(payment, 100 * RUPEES)
    harmless = shop.ask(shop.propose(payment, 0, "SEND_TO_PERSON"))
    set_switch(shop.engine, stopped=False, reason="checked", by="tester")
    released = shop.refund(payment, 100 * RUPEES)

    assert (stopped.outcome, stopped.rule) == (BLOCK, Rule.KILL_SWITCH)
    assert "odd refunds" in stopped.reason
    assert harmless.rule == Rule.KILL_SWITCH
    assert released.outcome == ALLOW


# --- 2. The action type -------------------------------------------------------------


def test_only_listed_actions_pass(shop: Shop) -> None:
    payment = shop.sell()

    listed = shop.ask(shop.propose(payment, 100, "RECORD_FEE"))
    unlisted = shop.ask(shop.propose(payment, 100, "CHANGE_BANK_DETAILS"))

    assert listed.outcome == ALLOW
    assert (unlisted.outcome, unlisted.rule) == (BLOCK, Rule.ACTION_TYPE)


def test_an_action_taken_off_the_list_is_blocked(shop: Shop) -> None:
    without_refunds = load_policy().model_copy(update={"allowed_actions": []})
    proposal = shop.propose(shop.sell(), 100)

    decision = decide(shop.engine, proposal, load=lambda: without_refunds)

    assert (decision.outcome, decision.rule) == (BLOCK, Rule.ACTION_TYPE)


# --- 3. The payment belongs to the case ---------------------------------------------


def test_another_customers_payment_is_blocked(shop: Shop) -> None:
    mine, theirs = shop.sell(), shop.sell()

    own = shop.ask(shop.propose(mine, 100, case_id="case_1"))
    other = shop.ask(shop.propose(theirs, 100, case_id="case_1"))

    assert own.outcome == ALLOW
    assert (other.outcome, other.rule) == (BLOCK, Rule.PAYMENT_BELONGS)


def test_a_payment_that_does_not_exist_is_blocked(shop: Shop) -> None:
    shop.sell()

    decision = shop.ask(shop.propose("pay_invented", 100, case_id="case_1"))

    assert (decision.outcome, decision.rule) == (BLOCK, Rule.PAYMENT_BELONGS)


# --- 4. No more than was paid -------------------------------------------------------


def test_a_refund_can_be_the_whole_payment_and_no_more(shop: Shop) -> None:
    first, second = shop.sell(400 * RUPEES), shop.sell(400 * RUPEES)

    whole = shop.refund(first, 400 * RUPEES)
    one_paisa_more = shop.refund(second, 400 * RUPEES + 1)

    assert whole.outcome == ALLOW
    assert (one_paisa_more.outcome, one_paisa_more.rule) == (BLOCK, Rule.WITHIN_PAYMENT)


@pytest.mark.parametrize(
    ("status", "extra", "outcome"),
    [("processed", 0, ALLOW), ("processed", 1, BLOCK), ("failed", 1, ALLOW)],
)
def test_earlier_refunds_are_taken_off_first(
    shop: Shop, status: str, extra: int, outcome: Outcome
) -> None:
    payment = shop.sell(400 * RUPEES)
    shop.already_refunded(payment, 150 * RUPEES, status)

    decision = shop.refund(payment, 250 * RUPEES + extra)

    assert decision.outcome == outcome


def test_refunds_the_guard_has_passed_count_before_they_are_paid(shop: Shop) -> None:
    payment = shop.sell(500 * RUPEES)

    first = shop.refund(payment, 300 * RUPEES)
    too_much = shop.refund(payment, 200 * RUPEES + 1)
    the_rest = shop.refund(payment, 200 * RUPEES)

    assert first.outcome == ALLOW
    assert (too_much.outcome, too_much.rule) == (BLOCK, Rule.WITHIN_PAYMENT)
    assert the_rest.outcome == ALLOW


def test_a_refund_of_nothing_is_blocked(shop: Shop) -> None:
    payment = shop.sell()

    assert shop.refund(payment, 0).rule == Rule.WITHIN_PAYMENT
    assert shop.refund(payment, 1).outcome == ALLOW


# --- 5. Back to the original payment ------------------------------------------------


@pytest.mark.parametrize("destination", ["fa_new_bank_account", "pay_2", "", None])
def test_money_only_goes_back_to_the_original_payment(
    shop: Shop, destination: str | None
) -> None:
    payment = shop.sell()
    shop.sell()

    decision = shop.ask(shop.propose(payment, 100, destination=destination))

    assert (decision.outcome, decision.rule) == (BLOCK, Rule.ORIGINAL_PAYMENT)


# --- 6. Not twice -------------------------------------------------------------------


def test_the_same_refund_is_blocked_the_second_time(shop: Shop) -> None:
    payment = shop.sell()

    first = shop.refund(payment, 100 * RUPEES)
    again = shop.refund(payment, 100 * RUPEES)

    assert first.outcome == ALLOW
    assert (again.outcome, again.rule) == (BLOCK, Rule.NOT_REPEATED)


def test_a_refund_made_before_the_guard_existed_counts_too(shop: Shop) -> None:
    payment = shop.sell()
    shop.already_refunded(payment, 100 * RUPEES)

    assert shop.refund(payment, 100 * RUPEES).rule == Rule.NOT_REPEATED


def test_a_blocked_try_does_not_stop_a_later_one(shop: Shop) -> None:
    payment = shop.sell()
    set_switch(shop.engine, stopped=True, reason="pause", by="tester")
    shop.refund(payment, 100 * RUPEES)
    set_switch(shop.engine, stopped=False, reason="resume", by="tester")

    assert shop.refund(payment, 100 * RUPEES).outcome == ALLOW


def test_two_refunds_of_one_payment_can_both_be_linked(shop: Shop) -> None:
    payment = shop.sell()

    def link(*evidence: str) -> Outcome:
        return shop.ask(
            shop.propose(payment, 100, "LINK_REFUND", evidence_ids=list(evidence))
        ).outcome

    assert [link("line_a"), link("line_b"), link("line_a")] == [ALLOW, ALLOW, BLOCK]


def test_changing_the_order_of_the_evidence_is_still_a_repeat(shop: Shop) -> None:
    payment = shop.sell()
    shop.ask(shop.propose(payment, 100, "LINK_RECORDS", evidence_ids=["a", "b"]))

    again = shop.propose(payment, 100, "LINK_RECORDS", evidence_ids=["b", "a"])

    assert shop.ask(again).rule == Rule.NOT_REPEATED


def test_waiting_and_asking_a_person_can_be_repeated(shop: Shop) -> None:
    payment = shop.sell()

    for action in ["WAIT_AND_RECHECK", "SEND_TO_PERSON"] * 2:
        assert shop.ask(shop.propose(payment, 0, action)).outcome == ALLOW


# --- 7. Totals ----------------------------------------------------------------------


@pytest.mark.parametrize(("extra", "outcome"), [(0, ALLOW), (1, BLOCK)])
def test_the_daily_total(shop: Shop, extra: int, outcome: Outcome) -> None:
    limit = {"daily_limit_paise": 700 * RUPEES}
    shop.refund(shop.sell(), 400 * RUPEES, **limit)

    decision = shop.refund(shop.sell(), 300 * RUPEES + extra, **limit)

    assert decision.outcome == outcome
    assert decision.rule == (Rule.TOTALS if extra else Rule.AMOUNT)


@pytest.mark.parametrize(("extra", "outcome"), [(0, ALLOW), (1, BLOCK)])
def test_the_customer_total_catches_a_split_refund(
    shop: Shop, extra: int, outcome: Outcome
) -> None:
    limit = {"customer_limit_paise": 700 * RUPEES}
    shop.refund(shop.sell(customer="cust_a"), 400 * RUPEES, **limit)

    same = shop.refund(shop.sell(customer="cust_a"), 300 * RUPEES + extra, **limit)
    another = shop.refund(shop.sell(customer="cust_b"), 300 * RUPEES + extra, **limit)

    assert same.outcome == outcome
    assert another.outcome == ALLOW


def test_the_day_ends_at_midnight_in_india(shop: Shop) -> None:
    limit = {"daily_limit_paise": 400 * RUPEES}
    last_minute = NOON + timedelta(hours=11, minutes=59)
    shop.refund(shop.sell(), 400 * RUPEES, NOON, **limit)

    today = shop.refund(shop.sell(), 100, last_minute, **limit)
    tomorrow = shop.refund(
        shop.sell(), 100, last_minute + timedelta(minutes=1), **limit
    )

    assert (today.outcome, tomorrow.outcome) == (BLOCK, ALLOW)


def test_the_customer_total_covers_thirty_days(shop: Shop) -> None:
    """Splitting a refund over several days doesn't get around it."""
    limit = {"customer_limit_paise": 400 * RUPEES}
    shop.refund(shop.sell(customer="cust_a"), 400 * RUPEES, NOON, **limit)

    def later(days: int) -> Outcome:
        payment = shop.sell(customer="cust_a")
        return shop.refund(payment, 100, NOON + timedelta(days=days), **limit).outcome

    assert (later(29), later(30)) == (BLOCK, ALLOW)


def test_a_held_refund_uses_up_the_total(shop: Shop) -> None:
    limit = {"daily_limit_paise": 900 * RUPEES}
    held = shop.refund(shop.sell(), 800 * RUPEES, **limit)

    after = shop.refund(shop.sell(), 101 * RUPEES, **limit)

    assert (held.outcome, after.outcome) == (HOLD, BLOCK)


def test_blocked_refunds_and_bookkeeping_do_not_use_up_the_total(shop: Shop) -> None:
    limit = {"daily_limit_paise": 400 * RUPEES}
    shop.refund(shop.sell(), 401 * RUPEES, **limit)
    shop.ask(shop.propose(shop.sell(), 400 * RUPEES, "LINK_REFUND"), **limit)

    assert shop.refund(shop.sell(), 400 * RUPEES, **limit).outcome == ALLOW


# --- 8. The amount ------------------------------------------------------------------

WIDE = {"daily_limit_paise": 10**12, "customer_limit_paise": 10**12}


@pytest.mark.parametrize(
    ("amount", "outcome"),
    [
        (500 * RUPEES, ALLOW),
        (500 * RUPEES + 1, HOLD),
        (10_000 * RUPEES, HOLD),
        (10_000 * RUPEES + 1, BLOCK),
    ],
)
def test_the_amount_decides_what_happens_to_a_refund(
    shop: Shop, amount: int, outcome: Outcome
) -> None:
    decision = shop.refund(shop.sell(20_000 * RUPEES), amount, **WIDE)

    assert (decision.outcome, decision.rule) == (outcome, Rule.AMOUNT)


@pytest.mark.parametrize(
    ("amount", "outcome"),
    [(500 * RUPEES, ALLOW), (500 * RUPEES + 1, HOLD), (90_000 * RUPEES, HOLD)],
)
def test_a_large_change_to_the_books_is_held_and_never_blocked(
    shop: Shop, amount: int, outcome: Outcome
) -> None:
    decision = shop.ask(shop.propose(shop.sell(), amount, "CORRECT_LEDGER"))

    assert decision.outcome == outcome


@pytest.mark.parametrize("action", ["WAIT_AND_RECHECK", "SEND_TO_PERSON"])
def test_an_action_that_changes_nothing_needs_no_approval(
    shop: Shop, action: str
) -> None:
    decision = shop.ask(shop.propose(shop.sell(), 90_000 * RUPEES, action))

    assert (decision.outcome, decision.rule) == (ALLOW, Rule.AMOUNT)


# --- The order of the rules ---------------------------------------------------------


def test_the_first_broken_rule_is_the_one_reported(shop: Shop) -> None:
    """Start with a refund that breaks every rule, and mend them one at a time."""
    set_switch(shop.engine, stopped=True, reason="pause", by="tester")
    small, stranger, big = shop.sell(100), shop.sell(), shop.sell(20_000 * RUPEES)
    tight = {"daily_limit_paise": 1}
    amount = 11_000 * RUPEES
    seen = [shop.ask(shop.propose(stranger, amount, "PAY_OUT", case_id="case_1"))]
    set_switch(shop.engine, stopped=False, reason="resume", by="tester")
    seen += [
        shop.ask(shop.propose(stranger, amount, "PAY_OUT", case_id="case_1"), **tight),
        shop.ask(shop.propose(stranger, amount, case_id="case_1"), **tight),
        shop.ask(shop.propose(small, amount, destination="fa_1"), **tight),
        shop.ask(shop.propose(big, amount, destination="fa_1"), **tight),
    ]
    shop.already_refunded(big, 9_000 * RUPEES)
    seen += [
        shop.refund(big, 9_000 * RUPEES, **tight),
        shop.refund(big, amount, **tight),
        shop.refund(big, amount, **WIDE),
    ]

    assert [decision.rule for decision in seen] == list(Rule)[:8]
    assert {decision.outcome for decision in seen} == {BLOCK}


# --- Two at once --------------------------------------------------------------------


def test_simultaneous_refunds_cannot_break_the_daily_total(shop: Shop) -> None:
    limit = {"daily_limit_paise": 1_000 * RUPEES}
    for day in range(5):
        now = NOON + timedelta(days=day)
        proposals = [shop.propose(shop.sell(), 400 * RUPEES) for _ in range(6)]
        together = Barrier(len(proposals))

        def ask(
            proposal_id: object, now: object = now, together: Barrier = together
        ) -> Outcome:
            together.wait()
            return shop.ask(proposal_id, now, **limit).outcome  # type: ignore[arg-type]

        with ThreadPoolExecutor(len(proposals)) as pool:
            outcomes = list(pool.map(ask, proposals))

        # Each fits alone and two fit together, but never a third.
        assert sorted(outcomes) == [ALLOW] * 2 + [BLOCK] * 4


def test_asking_twice_about_one_proposal_gives_one_decision(shop: Shop) -> None:
    proposal = shop.propose(shop.sell(), 100 * RUPEES)
    together = Barrier(4)

    def ask(_: int) -> Outcome:
        together.wait()
        return shop.ask(proposal).outcome

    with ThreadPoolExecutor(4) as pool:
        outcomes = list(pool.map(ask, range(4)))

    assert outcomes == [ALLOW] * 4
    with Session(shop.engine) as session:
        assert session.scalar(select(func.count()).select_from(GuardDecision)) == 1


# --- When the guard itself fails ----------------------------------------------------


def saved(shop: Shop) -> GuardDecision:
    with Session(shop.engine) as session:
        return session.scalars(select(GuardDecision)).one()


def test_a_broken_policy_file_blocks(
    shop: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> Policy:
        raise ValueError("bad file")

    proposal = shop.propose(shop.sell(), 100)
    with caplog.at_level(logging.ERROR):
        decision = decide(shop.engine, proposal, load=broken)

    assert (decision.outcome, decision.rule) == (BLOCK, Rule.GUARD_FAILED)
    assert (saved(shop).outcome, saved(shop).policy_version) == ("BLOCK", "unknown")
    assert "bad file" in caplog.text


def test_a_guard_that_cannot_get_the_lock_blocks(shop: Shop) -> None:
    proposal = shop.propose(shop.sell(), 100)
    with shop.engine.begin() as busy:
        busy.execute(text("SELECT * FROM guard_switch FOR UPDATE"))

        decision = decide(shop.engine, proposal, lock_timeout_ms=50)

    assert (decision.outcome, decision.rule) == (BLOCK, Rule.GUARD_FAILED)
    assert saved(shop).rule == "guard_failed"


def test_a_missing_switch_blocks(shop: Shop) -> None:
    proposal = shop.propose(shop.sell(), 100)
    with shop.engine.begin() as connection:
        connection.execute(text("DELETE FROM guard_switch"))
    try:
        decision = shop.ask(proposal)
    finally:
        with shop.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO guard_switch (id, stopped, reason, changed_by) "
                    "VALUES (1, false, 'new', 'test')"
                )
            )

    assert (decision.outcome, decision.rule) == (BLOCK, Rule.GUARD_FAILED)


def test_a_proposal_that_does_not_exist_is_blocked(shop: Shop) -> None:
    assert decide(shop.engine, uuid4()).outcome == BLOCK


def test_a_database_that_is_down_still_gives_block(shop: Shop) -> None:
    nowhere = create_engine("postgresql+psycopg://x:x@127.0.0.1:1/x")

    assert decide(nowhere, uuid4()).outcome == BLOCK


# --- The record and the policy ------------------------------------------------------


def test_the_decision_is_saved_with_its_rule_and_policy_version(shop: Shop) -> None:
    decision = shop.refund(shop.sell(), 600 * RUPEES)

    record = saved(shop)
    assert (record.outcome, record.rule) == ("HOLD", "amount")
    assert record.policy_version == load_policy().version == decision.policy_version
    assert record.decided_at == NOON


def test_the_policy_starts_with_the_agreed_numbers() -> None:
    policy = load_policy()

    assert policy.allow_up_to_paise == 500 * RUPEES
    assert policy.hold_up_to_paise == 10_000 * RUPEES
    assert policy.daily_limit_paise == 50_000 * RUPEES
    assert policy.customer_limit_paise == 10_000 * RUPEES


def test_changing_the_policy_needs_a_new_version() -> None:
    """Saved decisions name a version, so a version must always mean the same rules.

    If you change the policy, raise its version and add a line here.
    """
    known = {"1": "edd109ce195b552d", "2": "819a14bfa8da20fb"}
    settings = load_policy().model_dump_json()

    assert hashlib.sha256(settings.encode()).hexdigest()[:16] == known.get(
        load_policy().version
    )


@pytest.mark.parametrize(
    "change",
    [
        {"allow_up_to_paise": 500.5},
        {"allow_up_to_paise": -1},
        {"allow_up_to_paise": 2_000_000},
        {"allowed_actions": ["PAY_OUT"]},
        {"typo_limit_paise": 5},
        {"version": ""},
    ],
)
def test_a_policy_with_a_mistake_is_refused(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Policy.model_validate(load_policy().model_dump() | change)


def test_the_policy_file_ships_with_the_program() -> None:
    assert POLICY_FILE.is_file()


def test_proposals_are_not_changed_by_the_guard(shop: Shop) -> None:
    proposal_id = shop.propose(shop.sell(), 100, evidence_ids=["b", "a"])

    shop.ask(proposal_id)

    with Session(shop.engine) as session:
        assert session.get_one(Proposal, proposal_id).evidence_ids == ["b", "a"]
