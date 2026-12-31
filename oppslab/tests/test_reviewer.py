"""The dispute agent with a scripted model, on the real database."""

from collections.abc import Iterator
from itertools import count
from typing import Any

import pytest
from scripted import Move, ScriptedModel, decision, draft, said, stopped
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from worlds import RAISED_AT, play

from oppslab.casefile import CaseFile, read_case
from oppslab.models import Base, Recommendation
from oppslab.reviewer import Limits, ModelBusyError, Review, review
from oppslab.rulebook import Reason
from oppslab.testdata.generator import SEED, Dataset, generate
from oppslab.testdata.load import load
from oppslab.testdata.recipes import (
    Recipe,
    customer_said_it_came,
    parcel_lost,
    refund_not_on_the_statement,
)

FIGHT, ACCEPT, NEEDS_PROOF = Recommendation


@pytest.fixture
def fightable(session: Session) -> CaseFile:
    return play(session, customer_said_it_came, Reason.GOODS_NOT_RECEIVED)


def run(file: CaseFile, *moves: Move, **options: Any) -> Review:  # noqa: ANN401
    return review(file, RAISED_AT, ScriptedModel(*moves), **options)


def good_draft(file: CaseFile) -> Move:
    return draft(("The parcel was delivered.", file.events("TO_CUSTOMER")[-1].id))


# --- Right answers get through ------------------------------------------------------


@pytest.fixture(scope="module")
def cases(engine: Engine) -> Iterator[Dataset]:
    data = generate(SEED)
    with Session(engine) as owner, owner.begin():
        load(owner, data)
    yield data
    tables = ", ".join(str(table) for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables}"))


def test_every_right_answer_to_a_practice_case_is_accepted(
    cases: Dataset, engine: Engine
) -> None:
    practice = [answer for answer in cases.answers if answer.split == "practice"]
    with Session(engine) as records:
        for answer in practice:
            file = read_case(records, answer.dispute_id)
            reply = draft(("The records show this.", answer.evidence_ids[0]))
            result = review(
                file,
                file.dispute.created_at,
                ScriptedModel(
                    decision(
                        answer.recommendation, answer.evidence_ids, answer.missing_proof
                    ),
                    reply,
                ),
            )
            assert result.stop_reason == "answered", (answer.variant, result.detail)
            assert result.recommendation == answer.recommendation
            assert (result.draft is not None) == (answer.recommendation == FIGHT)
    assert len(practice) == 30


def test_a_case_to_fight_gets_a_cited_draft(fightable: CaseFile) -> None:
    result = run(
        fightable, decision(FIGHT, [fightable.payment.id]), good_draft(fightable)
    )

    assert result.recommendation == FIGHT
    assert result.draft is not None
    assert result.draft.text == "The parcel was delivered."
    assert (result.input_tokens, result.output_tokens) == (200, 20)
    assert result.cost_microusd == 450
    assert result.rule_id == "upi-1064"


@pytest.mark.parametrize(
    ("recipe", "reason", "says", "missing"),
    [
        (parcel_lost, Reason.GOODS_NOT_RECEIVED, ACCEPT, []),
        (
            refund_not_on_the_statement,
            Reason.REFUND_NOT_PROCESSED,
            NEEDS_PROOF,
            ["BANK_STATEMENT"],
        ),
    ],
)
def test_no_reply_is_written_unless_the_store_should_fight(
    session: Session,
    recipe: Recipe,
    reason: Reason,
    says: str,
    missing: list[str],  # noqa: ANN401
) -> None:
    file = play(session, recipe, reason)
    model = ScriptedModel(decision(says, [file.payment.id], missing))

    result = review(file, RAISED_AT, model)

    assert (result.recommendation, result.draft) == (says, None)
    assert model.wanted == ["Decision"]


# --- The model is not asked when code already knows ---------------------------------


def test_after_the_deadline_the_model_is_never_asked(fightable: CaseFile) -> None:
    model = ScriptedModel()

    result = review(fightable, fightable.dispute.respond_by, model)

    assert result.stop_reason == "not_started"
    assert result.detail is not None and "deadline" in result.detail
    assert (result.recommendation, result.cost_microusd) == (None, 0)
    assert model.seen == []


# --- Wrong answers go back once -----------------------------------------------------


def bad_decisions(file: CaseFile) -> dict[str, Move]:
    real = [file.payment.id]
    return {
        "scan_madeup00000001 is not in this case": decision(
            FIGHT, [*real, "scan_madeup00000001"]
        ),
        "no evidence": decision(ACCEPT, []),
        "needs at least one kind": decision(NEEDS_PROOF, real),
        "only NEEDS_PROOF": decision(FIGHT, real, ["DELIVERY_PROOF"]),
        "BANK_STATEMENT is not proof this rule asks for": decision(
            NEEDS_PROOF, real, ["BANK_STATEMENT"]
        ),
    }


@pytest.mark.parametrize("problem", list(range(5)))
def test_a_bad_decision_is_sent_back_and_then_rejected(
    fightable: CaseFile, problem: int
) -> None:
    why, bad = list(bad_decisions(fightable).items())[problem]
    model = ScriptedModel(bad, bad)

    result = review(fightable, RAISED_AT, model)

    assert (result.stop_reason, result.recommendation) == ("rejected", None)
    assert result.detail is not None and why in result.detail
    assert why in str(model.seen[1][-1]["content"])


def test_a_corrected_decision_counts(fightable: CaseFile) -> None:
    result = run(
        fightable,
        decision(ACCEPT, ["scan_madeup00000001"]),
        decision(ACCEPT, [fightable.payment.id]),
    )

    assert (result.stop_reason, result.recommendation) == ("answered", ACCEPT)
    assert result.corrections == 1


def test_a_correction_only_adds_to_the_conversation(fightable: CaseFile) -> None:
    """Claude can refuse its own earlier thinking if anything before it was edited."""
    bad = decision(ACCEPT, [])
    model = ScriptedModel(bad, decision(ACCEPT, [fightable.payment.id]))

    review(fightable, RAISED_AT, model)

    first, second = model.seen
    assert second[: len(first)] == first
    assert isinstance(bad, type(decision(ACCEPT, [])))
    assert second[len(first)] == {"role": "assistant", "content": bad.content}
    assert model.system[0] == model.system[1]


def test_a_draft_with_an_invented_amount_is_sent_back(fightable: CaseFile) -> None:
    payment_id = fightable.payment.id
    model = ScriptedModel(
        decision(FIGHT, [payment_id]),
        draft(("The customer paid ₹1.23.", payment_id)),
        good_draft(fightable),
    )

    result = review(fightable, RAISED_AT, model)

    assert "₹1.23 is not in the evidence" in str(model.seen[2][-1]["content"])
    assert result.draft is not None
    assert result.corrections == 1


def test_a_draft_that_fails_twice_is_thrown_away_but_the_advice_stays(
    fightable: CaseFile,
) -> None:
    bad = draft(("The customer paid ₹1.23.", fightable.payment.id))

    result = run(fightable, decision(FIGHT, [fightable.payment.id]), bad, bad)

    assert (result.stop_reason, result.recommendation) == ("answered", FIGHT)
    assert result.draft is None
    assert result.draft_problem is not None and "₹1.23" in result.draft_problem


# --- When the model gives nothing usable --------------------------------------------


@pytest.mark.parametrize("why", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_an_unfinished_reply_is_not_an_answer(fightable: CaseFile, why: str) -> None:
    result = run(fightable, stopped(why))

    assert (result.stop_reason, result.detail) == ("no_answer", why)
    assert result.recommendation is None


def test_a_reply_that_is_not_json_is_sent_back(fightable: CaseFile) -> None:
    result = run(fightable, said("I think"), said("I still think"))

    assert result.stop_reason == "rejected"


def test_a_busy_service_says_nothing_about_the_case(fightable: CaseFile) -> None:
    result = run(fightable, ModelBusyError("RateLimitError"))

    assert (result.stop_reason, result.detail) == ("model_error", "RateLimitError")


def test_our_own_mistakes_are_not_hidden(fightable: CaseFile) -> None:
    with pytest.raises(PermissionError):
        run(fightable, PermissionError("bad key"))


# --- Limits -------------------------------------------------------------------------


def test_stops_when_the_time_is_up(fightable: CaseFile) -> None:
    ticks = count(0, 40)  # 40 seconds pass between any two looks at the clock.
    bad = decision(ACCEPT, [])

    result = run(fightable, bad, bad, clock=lambda: float(next(ticks)))

    assert (result.stop_reason, result.recommendation) == ("out_of_time", None)


def test_stops_when_the_money_is_spent(fightable: CaseFile) -> None:
    bad = decision(ACCEPT, [], tokens=(20_000, 0))  # 3 cents.

    result = run(fightable, bad, bad, limits=Limits(cost_microusd=20_000))

    assert (result.stop_reason, result.cost_microusd) == ("out_of_budget", 30_000)
