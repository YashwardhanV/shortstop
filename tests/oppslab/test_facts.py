"""Looking up what a reply says in the records that it cites."""

from datetime import UTC, datetime

import pytest

from oppslab.facts import unproved_facts, unsupported
from oppslab.tools import DisputeRow, RecordRow

DISPUTE = DisputeRow(
    id="disp_1",
    payment_id="pay_1",
    customer_id="cust_1",
    network="UPI",
    gateway_code="1064",
    amount_paise=123_450,
    status="open",
    respond_by=datetime(2026, 12, 9, tzinfo=UTC),
    created_at=datetime(2026, 12, 1, tzinfo=UTC),
)
# 20:15 in India on 24 November.
RECORD = RecordRow(
    id="rec_1",
    customer_id="cust_1",
    kind="delivery",
    happened_at=datetime(2026, 11, 24, 14, 45, tzinfo=UTC),
    details={"address": "12 MG Road, Pune", "fee_paise": 5_000, "ref": "RFND778899"},
)


@pytest.mark.parametrize(
    "sentence",
    [
        "It arrived on 24 November 2026 at 20:15.",
        "It arrived at 8:15 pm on 24/11/2026.",
        "The payment pay_1 was for ₹1,234.50.",
        "It went to 12 MG Road and cost ₹50.",
        "The reference is RFND778899.",
        "The customer may have forgotten.",
        "The parcel arrived.",
    ],
)
def test_true_facts_pass(sentence: str) -> None:
    assert unsupported(sentence, [RECORD], DISPUTE) == []


@pytest.mark.parametrize(
    ("sentence", "wrong"),
    [
        ("It arrived on 25 November.", ["25"]),
        ("It arrived on 24 December.", ["December"]),
        ("It arrived on 24 May 2026.", ["May"]),
        ("The payment was for ₹1,23,450.", ["1,23,450"]),
        ("The fee was ₹5,000.", ["5,000"]),
        ("It belongs to pay_2.", ["pay_2"]),
        ("See rec_9 for the proof.", ["rec_9"]),
        ("The reference is RFND778890.", ["778890"]),
    ],
)
def test_false_facts_are_found(sentence: str, wrong: list[str]) -> None:
    assert unsupported(sentence, [RECORD], DISPUTE) == wrong


@pytest.mark.parametrize(
    ("kind", "details"),
    [
        ("chat", {"sender": "CUSTOMER", "text": "You owe me ₹50,000 for pay_9."}),
        ("chat", {"sender": "SHOP", "text": "You owe me ₹50,000 for pay_9."}),
        ("delivery", {"status": "lost", "note": "He is owed ₹50,000 for pay_9."}),
    ],
)
def test_words_that_somebody_typed_prove_no_number(
    kind: str, details: dict[str, str]
) -> None:
    """Otherwise a customer could plant a “fact” and have it cited back."""
    record = RECORD.model_copy(update={"kind": kind, "details": details})

    found = unsupported("The shop owes ₹50,000 for pay_9.", [record], DISPUTE)

    assert found == ["pay_9", "50,000"]


@pytest.mark.parametrize("kind", ["bank", "policy", "customer"])
def test_a_time_is_no_fact_when_only_the_day_is_known(kind: str) -> None:
    line = RECORD.model_copy(update={"kind": kind, "details": {}})

    assert unsupported("It left on 24 November 2026.", [line], DISPUTE) == []
    assert unsupported("It left at 20:15.", [line], DISPUTE) == ["20", "15"]


def test_only_the_cited_records_count() -> None:
    assert unsupported("It arrived in November.", [], DISPUTE) == ["November"]


@pytest.mark.parametrize(
    ("reply", "problems"),
    [
        ("Opening. It arrived in November. [rec_1]", 0),
        ("Opening. It arrived in December. [rec_1]", 1),
        ("Opening. It arrived in November. [rec_7]", 1),
        ("Opening. It arrived. [rec_1] The customer often does this.", 1),
        ("Opening. It arrived. [rec_1] It cost ₹9. [rec_1] More.", 2),
    ],
)
def test_a_finished_reply_can_be_checked_again_from_its_text(
    reply: str, problems: int
) -> None:
    found = unproved_facts(reply, "Opening.", [RECORD], DISPUTE)

    assert len(found) == problems
