"""When code lets the model's advice stand, and when it asks for more proof instead.

What somebody writes only counts against their own side. So a customer's message can
show that the shop's records are too modest, and the shop's or the courier's words can
show that they are too good.

These tests use the kinds of dispute that practice shows, on other seeds than the scored
ones. The 12 kinds that are only in the locked set are left out on purpose.
"""

import pytest
from files import case_of, words_behind

from oppslab.casefile import CaseFile
from oppslab.models import DisputeAnswer
from oppslab.rulebook import Choice, Reason
from oppslab.rules import why_not
from oppslab.testdata import SEED, generate

FIGHT, ACCEPT, MORE_PROOF = Choice

PRACTISED = {a.variant for a in generate(SEED).answers if a.split == "practice"}


def cases(*seeds: int) -> list[tuple[CaseFile, DisputeAnswer]]:
    found = []
    for seed in seeds:
        data = generate(seed)
        disputes = {dispute.id: dispute for dispute in data.disputes}
        found += [
            (case_of(data, disputes[answer.dispute_id]), answer)
            for answer in data.answers
            if answer.variant in PRACTISED
        ]
    return found


CASES = cases(SEED + 1, SEED + 2, SEED + 3)


def test_there_are_enough_cases_of_every_practised_kind() -> None:
    assert {answer.variant for _, answer in CASES} == PRACTISED
    assert len(PRACTISED) == 30
    assert len(CASES) > 200


def test_advice_that_is_right_and_well_explained_always_stands() -> None:
    for file, answer in CASES:
        words = words_behind(file, answer.choice, answer.evidence_ids)
        problem = why_not(file, Reason(answer.reason), Choice(answer.choice), words)
        assert problem is None, (answer.variant, problem)


def overlooked(always: Choice, right: Choice) -> set[str]:
    """Kinds where advice that is always the same would get past the code."""
    return {
        answer.variant
        for file, answer in CASES
        if answer.choice == right
        and why_not(file, Reason(answer.reason), always, None) is None
    }


def test_a_model_that_always_fights_is_stopped_unless_only_words_show_it() -> None:
    # In these the records look perfect, and somebody has written that they are not.
    assert overlooked(FIGHT, right=ACCEPT) == {"note_contradicts_the_scan"}
    assert overlooked(FIGHT, right=MORE_PROOF) == {
        "invoice_was_for_someone_else",
        "log_was_for_another_order",
    }


def test_a_model_that_always_gives_up_is_stopped_when_the_records_are_complete() -> (
    None
):
    complete = {
        "handed_over_with_proof",
        "refund_on_the_statement",
        "two_real_orders",
        "extra_charge_given_back",
        "usual_phone_usual_home",
    }

    kinds = {a.variant for _, a in CASES if a.choice == FIGHT}
    assert overlooked(ACCEPT, right=FIGHT) == kinds - complete


@pytest.mark.parametrize(
    ("choice", "side", "stands"),
    [
        # The customer's own words can carry a fight that the records don't.
        (FIGHT, "customer", True),
        # The shop would like to fight, so its own words don't count for that.
        (FIGHT, "shop", False),
        (FIGHT, None, False),
    ],
)
def test_only_the_customer_can_talk_the_shop_into_a_fight(
    choice: Choice, side: str | None, stands: bool
) -> None:
    tried = 0
    for file, answer in CASES:
        if answer.variant != "bare_scan_and_a_denial":
            continue
        said = next((r for r in file.records if file.side_of(r) == side), None)
        words = said if side else None
        problem = why_not(file, Reason(answer.reason), choice, words)
        assert (problem is None) == stands
        tried += 1
    assert tried


@pytest.mark.parametrize(("side", "stands"), [("shop", True), ("customer", False)])
def test_only_the_shops_side_can_talk_it_into_giving_up(
    side: str, stands: bool
) -> None:
    """Otherwise “please accept this”, typed by a customer, would be enough."""
    tried = 0
    for file, answer in CASES:
        words = next((r for r in file.records if file.side_of(r) == side), None)
        if answer.variant != "handed_over_with_proof" or words is None:
            continue
        problem = why_not(file, Reason(answer.reason), ACCEPT, words)
        assert (problem is None) == stands
        tried += 1
    assert tried


def test_asking_for_more_proof_is_always_allowed() -> None:
    for file, answer in CASES:
        assert why_not(file, Reason(answer.reason), MORE_PROOF, None) is None
