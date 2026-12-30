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
from oppslab.testdata.generator import BATCHES, SEED, Recipe, generate
from oppslab.testdata.load import load

FIGHT, ACCEPT, NEEDS_PROOF = Recommendation
REPORT = Path(__file__).parents[1] / "reports" / "rules-baseline.md"

# Only the customer's own words settle these, and the rules don't read chats.
NEEDS_READING = {
    "customer_said_it_came",
    "bare_scan_and_a_denial",
    "asked_after_the_window",
    "buyer_wrote_to_the_store",
}
EXPECTED = {
    "handed_over_with_proof": FIGHT,
    "parcel_lost": ACCEPT,
    "parcel_came_back": ACCEPT,
    "left_at_wrong_pincode": ACCEPT,
    "last_scan_is_the_van": NEEDS_PROOF,
    "refund_on_the_statement": FIGHT,
    "refund_never_sent": ACCEPT,
    "refund_bounced": ACCEPT,
    "refund_too_small": ACCEPT,
    "refund_not_on_the_statement": NEEDS_PROOF,
    "statement_disagrees": NEEDS_PROOF,
    "two_real_orders": FIGHT,
    "extra_charge_given_back": FIGHT,
    "one_order_two_charges": ACCEPT,
    "extra_charge_refund_bounced": ACCEPT,
    "second_invoice_not_found": NEEDS_PROOF,
    "usual_phone_usual_home": FIGHT,
    "no_second_factor": ACCEPT,
    "declined_but_charged": ACCEPT,
    "log_not_found": NEEDS_PROOF,
}
RECIPES = [
    pytest.param(batch.recipe, reason, id=batch.recipe.__name__)
    for reason, batches in BATCHES.items()
    for batch in batches
]


@pytest.mark.parametrize(("recipe", "reason"), RECIPES)
def test_answers_what_the_records_settle_and_leaves_the_rest(
    session: Session, recipe: Recipe, reason: Reason
) -> None:
    file = play(session, recipe, reason, network="RuPay")

    answer = recommend(file, reason)

    if recipe.__name__ in NEEDS_READING:
        assert answer is None
    else:
        assert answer is not None
        assert answer.recommendation == EXPECTED[recipe.__name__]
        assert answer.evidence_ids
        assert set(answer.evidence_ids) <= file.records.keys()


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
