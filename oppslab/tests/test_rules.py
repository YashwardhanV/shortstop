"""The rules are only ever scored on practice cases. The locked ones stay unseen."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from worlds import play

from oppslab.baseline import Score, score_practice_cases, write_report
from oppslab.casefile import open_records
from oppslab.config import Settings
from oppslab.models import Base, Recommendation
from oppslab.rulebook import Reason
from oppslab.rules import recommend
from oppslab.testdata.generator import BATCHES, SEED, generate
from oppslab.testdata.load import load
from oppslab.testdata.recipes import Recipe

FIGHT, ACCEPT, NEEDS_PROOF = Recommendation
REPORT = Path(__file__).parents[1] / "reports" / "rules-baseline.md"

# What the rules say about each kind of case. None means they leave it for the agent.
SAID: dict[str, Recommendation | None] = {
    "handed_over_with_proof": FIGHT,
    "customer_said_it_came": None,
    "complained_then_found_it": None,
    "scans_stop_but_it_came": None,
    "parcel_lost": ACCEPT,
    "left_at_wrong_pincode": ACCEPT,
    "store_says_scan_was_wrong": None,
    "last_scan_is_the_van": NEEDS_PROOF,
    "bare_scan_and_a_denial": None,
    "guard_took_some_parcel": None,
    "refund_on_the_statement": FIGHT,
    "asked_after_the_window": None,
    "decided_to_keep_it": None,
    "refund_never_sent": ACCEPT,
    "refund_too_small": ACCEPT,
    "promised_without_a_return": None,
    "late_but_the_store_agreed": None,
    "refund_not_on_the_statement": NEEDS_PROOF,
    "statement_disagrees": NEEDS_PROOF,
    "two_real_orders": FIGHT,
    "extra_charge_given_back": FIGHT,
    "wanted_two_pieces": None,
    "one_order_two_charges": ACCEPT,
    "extra_charge_refund_bounced": ACCEPT,
    "app_ordered_again": None,
    "cancelled_the_second": None,
    "second_invoice_not_found": NEEDS_PROOF,
    "usual_phone_usual_home": FIGHT,
    "buyer_wrote_to_the_store": None,
    "explained_the_new_phone": None,
    "sent_as_a_gift": None,
    "no_second_factor": ACCEPT,
    "declined_but_charged": ACCEPT,
    "phone_was_stolen": None,
    "account_was_taken_over": None,
    "log_not_found": NEEDS_PROOF,
}
# Here the records look settled and the words say otherwise. Rules can't know that
# without reading, so these are the mistakes an agent has to avoid.
FOOLED = {
    "note_contradicts_the_scan": FIGHT,
    "took_store_credit": ACCEPT,
    "refund_sent_another_way": ACCEPT,
    "admitted_the_second_order": NEEDS_PROOF,
    "invoice_was_for_someone_else": FIGHT,
    "log_was_for_another_order": FIGHT,
}
RECIPES = [
    pytest.param(batch.recipe, reason, id=batch.recipe.__name__)
    for reason, batches in BATCHES.items()
    for batch in batches
]


@pytest.mark.parametrize(("recipe", "reason"), RECIPES)
def test_what_the_rules_say_about_each_kind_of_case(
    session: Session, recipe: Recipe, reason: Reason
) -> None:
    file = play(session, recipe, reason, network="RuPay")

    answer = recommend(file, reason)

    expected = (SAID | FOOLED)[recipe.__name__]
    assert (answer.recommendation if answer else None) == expected
    if answer:
        assert answer.evidence_ids
        assert set(answer.evidence_ids) <= file.records.keys()


def test_the_rules_are_right_unless_the_words_contradict_the_records() -> None:
    right = {a.variant: a.recommendation for a in generate(SEED).answers}

    assert all(said in (None, right[kind]) for kind, said in SAID.items())
    assert all(said != right[kind] for kind, said in FOOLED.items())
    assert SAID.keys() | FOOLED.keys() == right.keys()


@pytest.fixture(scope="module")
def score(engine: Engine, agent_settings: Settings) -> Iterator[Score]:
    """Scored the real way: records through the agent's login, answers through ours."""
    with Session(engine) as owner, owner.begin():
        load(owner, generate(SEED))
    with open_records(agent_settings) as records, Session(engine) as owner:
        result = score_practice_cases(records, owner)
    yield result
    tables = ", ".join(str(table) for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables}"))


def test_the_score_covers_exactly_the_30_practice_cases(score: Score) -> None:
    assert score.right + score.wrong + score.left == score.total == 30


def test_the_saved_baseline_is_what_the_rules_score_now(score: Score) -> None:
    """If a rule changes, run `make baseline` and commit the new report."""
    assert REPORT.read_text() == write_report(score)


def test_a_wrong_answer_is_counted_as_wrong() -> None:
    score = Score()

    score.add(Reason.CHARGED_TWICE, ACCEPT, FIGHT)
    score.add(Reason.CHARGED_TWICE, FIGHT, ACCEPT)
    score.add(Reason.CHARGED_TWICE, FIGHT, FIGHT)
    score.add(Reason.NOT_RECOGNISED, FIGHT, None)

    assert (score.right, score.wrong, score.left) == (1, 2, 1)
    # Only the first of the two mistakes fights a customer who was right.
    assert score.fought_wrongly == 1
