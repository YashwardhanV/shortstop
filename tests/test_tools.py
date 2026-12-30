"""Every tool is tested for a normal result, no result and too many results."""

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import Engine, insert, text

from shortstop.config import Settings
from shortstop.models import LedgerEntry, Payment, Refund, SettlementLine
from shortstop.testdata.generator import Dataset
from shortstop.tools import MAX_ROWS, Toolbox, open_toolbox

NOW = datetime(2026, 12, 1, tzinfo=UTC)
MANY = 25


def case_like(data: Dataset, variant: str) -> str:
    return next(a.case_id for a in data.answers if a.variant == variant)


def payment_like(data: Dataset, variant: str) -> str:
    case_id = case_like(data, variant)
    case = next(case for case in data.cases if case.id == case_id)
    payment_id = case.transaction_id or case.ledger_transaction_id
    assert payment_id is not None
    return payment_id


@pytest.fixture(scope="module")
def crowded(engine: Engine, test_cases: Dataset) -> Iterator[None]:
    """One order, payment and reference with more records than a tool may return."""
    payments = [
        {
            "id": f"pay_crowd{n:02}",
            "order_id": "order_crowd",
            "customer_id": "cust_crowd",
            "account_number": "ACC-1",
            "amount_paise": 100,
            "status": "captured",
            "method": "upi",
            "created_at": NOW,
        }
        for n in range(MANY)
    ]
    refunds = [
        {
            "id": f"rfnd_crowd{n:02}",
            "payment_id": "pay_crowd00",
            "amount_paise": 1,
            "status": "processed",
            "created_at": NOW,
        }
        for n in range(MANY)
    ]
    lines = [
        {
            "id": f"line_crowd{n:02}",
            "entity_id": f"adj_crowd{n:02}",
            "type": "adjustment",
            "debit": 1,
            "credit": 0,
            "amount": 1,
            "currency": "INR",
            "fee": 0,
            "tax": 0,
            "on_hold": False,
            "settled": True,
            "created_at": NOW,
            "settled_at": NOW,
            "settlement_id": "setl_crowd",
            "payment_id": "pay_crowd00",
            "description": "x" * 5_000,
        }
        for n in range(MANY)
    ]
    entries = [
        {
            "id": f"led_crowd{n:02}",
            "reference": reference,
            "account_number": "ACC-1",
            "entry_type": "PAYMENT",
            "amount_paise": 100,
            "entry_date": date(2026, 12, 1),
            "description": "Online sale",
        }
        for n, reference in enumerate(
            ["pay_crowd00"] * MANY + [f"pay_similar{chr(97 + i)}" for i in range(MANY)]
        )
    ]
    with engine.begin() as connection:
        connection.execute(insert(Payment), payments)
        connection.execute(insert(Refund), refunds)
        connection.execute(insert(SettlementLine), lines)
        connection.execute(insert(LedgerEntry), entries)
    yield
    # test_cases empties every table when this module is finished.


# --- get_case -----------------------------------------------------------------------


def test_get_case_returns_the_case(tools: Toolbox, test_cases: Dataset) -> None:
    case_id = case_like(test_cases, "fee_not_booked")

    result = tools.get_case(case_id)

    (row,) = result.rows
    assert row.id == case_id
    assert row.status == "AMOUNT_MISMATCH"
    assert row.ledger_amount_paise is not None
    assert row.gateway_amount_paise is not None
    assert row.difference_paise == row.ledger_amount_paise - row.gateway_amount_paise


def test_get_case_finds_nothing(tools: Toolbox) -> None:
    result = tools.get_case("case_missing")

    assert (result.rows, result.total, result.more) == ([], 0, False)


@pytest.mark.parametrize("pattern", ["%", "case_%", "*", "' OR '1'='1"])
def test_get_case_cannot_be_made_to_return_many(tools: Toolbox, pattern: str) -> None:
    assert tools.get_case(pattern).total == 0


# --- get_payment --------------------------------------------------------------------


def test_get_payment_returns_one_payment(tools: Toolbox, test_cases: Dataset) -> None:
    payment = test_cases.payments[0]

    (row,) = tools.get_payment(payment.id).rows

    assert (row.id, row.amount_paise) == (payment.id, payment.amount_paise)


def test_get_payment_finds_both_payments_of_an_order(
    tools: Toolbox, test_cases: Dataset
) -> None:
    second = payment_like(test_cases, "one_order_paid_twice")
    (row,) = tools.get_payment(second).rows

    both = tools.get_payment(row.order_id)

    assert both.total == 2
    assert second in {payment.id for payment in both.rows}


def test_get_payment_finds_nothing(tools: Toolbox) -> None:
    assert tools.get_payment("pay_missing").rows == []


def test_get_payment_stops_at_the_limit(tools: Toolbox, crowded: None) -> None:
    result = tools.get_payment("order_crowd")

    assert (len(result.rows), result.total, result.more) == (MAX_ROWS, MANY, True)


# --- list_refunds -------------------------------------------------------------------


def test_list_refunds_returns_each_refund(tools: Toolbox, test_cases: Dataset) -> None:
    payment_id = payment_like(test_cases, "two_refunds")

    result = tools.list_refunds(payment_id)

    assert result.total == 2
    assert {row.payment_id for row in result.rows} == {payment_id}


def test_list_refunds_finds_nothing(tools: Toolbox, test_cases: Dataset) -> None:
    payment_id = payment_like(test_cases, "fee_not_booked")

    assert tools.list_refunds(payment_id).rows == []


def test_list_refunds_stops_at_the_limit(tools: Toolbox, crowded: None) -> None:
    result = tools.list_refunds("pay_crowd00")

    assert (len(result.rows), result.total, result.more) == (MAX_ROWS, MANY, True)


# --- get_settlement_lines -----------------------------------------------------------


def test_get_settlement_lines_finds_a_payment_and_its_deductions(
    tools: Toolbox, test_cases: Dataset
) -> None:
    payment_id = payment_like(test_cases, "dispute_and_refund")

    result = tools.get_settlement_lines(payment_id)

    # The payment's own row uses entity_id; the other two use payment_id.
    assert sorted(row.type for row in result.rows) == [
        "adjustment",
        "payment",
        "refund",
    ]


def test_get_settlement_lines_finds_nothing(
    tools: Toolbox, test_cases: Dataset
) -> None:
    payment_id = payment_like(test_cases, "never_settled")

    assert tools.get_settlement_lines(payment_id).rows == []


def test_get_settlement_lines_stops_at_the_limit(tools: Toolbox, crowded: None) -> None:
    result = tools.get_settlement_lines("setl_crowd")

    assert (len(result.rows), result.total, result.more) == (MAX_ROWS, MANY, True)


def test_long_text_is_cut_short(tools: Toolbox, crowded: None) -> None:
    row = tools.get_settlement_lines("setl_crowd").rows[0]

    assert row.description is not None
    assert len(row.description) == 200


# --- find_ledger_entries ------------------------------------------------------------


def test_find_ledger_entries_returns_the_sale_and_the_fee(
    tools: Toolbox, test_cases: Dataset
) -> None:
    payment_id = payment_like(test_cases, "refund_not_booked")

    result = tools.find_ledger_entries(payment_id)

    assert sorted(row.entry_type for row in result.rows) == ["FEE", "PAYMENT"]


def test_find_ledger_entries_finds_nothing(tools: Toolbox, test_cases: Dataset) -> None:
    payment_id = payment_like(test_cases, "one_order_paid_twice")

    assert tools.find_ledger_entries(payment_id).rows == []


def test_find_ledger_entries_stops_at_the_limit(tools: Toolbox, crowded: None) -> None:
    result = tools.find_ledger_entries("pay_crowd00")

    assert (len(result.rows), result.total, result.more) == (MAX_ROWS, MANY, True)


# --- find_similar_references --------------------------------------------------------


def test_find_similar_references_finds_the_typo(
    tools: Toolbox, test_cases: Dataset
) -> None:
    payment_id = payment_like(test_cases, "reference_mistyped")

    (row,) = tools.find_similar_references(payment_id).rows

    assert row.edits_apart in (1, 2)
    assert not row.belongs_to_a_payment
    entries = tools.find_ledger_entries(row.reference).rows
    assert sorted(row.entry_ids) == sorted(entry.id for entry in entries)
    assert row.total_paise == sum(entry.amount_paise for entry in entries)


def test_find_similar_references_shows_when_two_are_equally_close(
    tools: Toolbox, test_cases: Dataset
) -> None:
    payment_id = payment_like(test_cases, "two_similar_references")

    result = tools.find_similar_references(payment_id)

    assert [row.edits_apart for row in result.rows] == [1, 1]


def test_find_similar_references_finds_nothing(
    tools: Toolbox, test_cases: Dataset
) -> None:
    # Its exact reference is in the books. That is a match, not a similar one.
    payment_id = payment_like(test_cases, "fee_not_booked")

    assert tools.find_similar_references(payment_id).rows == []


def test_find_similar_references_says_when_one_is_another_payments(
    tools: Toolbox, crowded: None
) -> None:
    """pay_crowd01 is one character from pay_crowd00, but it isn't a typo of it."""
    (row,) = tools.find_similar_references("pay_crowd01").rows

    assert (row.reference, row.belongs_to_a_payment) == ("pay_crowd00", True)


def test_find_similar_references_stops_at_the_limit(
    tools: Toolbox, crowded: None
) -> None:
    result = tools.find_similar_references("pay_similar_")

    assert (len(result.rows), result.total, result.more) == (MAX_ROWS, MANY, True)


# --- calculate ----------------------------------------------------------------------


def test_calculate_adds_and_subtracts_paise(tools: Toolbox) -> None:
    result = tools.calculate(add=[100_000], subtract=[2_360, 30_000])

    assert (result.total_paise, result.rupees) == (67_640, "676.40")


def test_calculate_refuses_an_empty_sum(tools: Toolbox) -> None:
    with pytest.raises(ValueError, match="at least one"):
        tools.calculate(add=[])


def test_calculate_refuses_too_many_numbers(tools: Toolbox) -> None:
    with pytest.raises(ValueError, match="at most 20"):
        tools.calculate(add=[1] * 15, subtract=[1] * 6)


@pytest.mark.parametrize("not_paise", [676.4, "67640", True, None])
def test_calculate_refuses_anything_but_whole_paise(
    tools: Toolbox, not_paise: object
) -> None:
    with pytest.raises(TypeError, match="whole paise"):
        tools.calculate(add=[not_paise])  # type: ignore[list-item]


# --- All of them --------------------------------------------------------------------


@pytest.mark.parametrize("bad_id", ["", "x" * 65, "pay_\x00", "pay_\n"])
@pytest.mark.parametrize(
    "tool",
    [
        "get_case",
        "get_payment",
        "list_refunds",
        "get_settlement_lines",
        "find_ledger_entries",
        "find_similar_references",
    ],
)
def test_a_malformed_id_is_refused(tools: Toolbox, tool: str, bad_id: str) -> None:
    with pytest.raises(ValueError, match="not a valid ID"):
        getattr(tools, tool)(bad_id)


def test_the_tools_use_the_agents_login(tools: Toolbox) -> None:
    assert tools.connection.scalar(text("SELECT current_user")) == "shortstop_agent"


def test_the_tools_refuse_a_login_that_can_read_the_answers(
    agent_settings: Settings,
) -> None:
    owner = agent_settings.model_copy(
        update={"agent_database_url": agent_settings.database_url}
    )

    with (
        pytest.raises(PermissionError, match="can read the answer key"),
        open_toolbox(owner),
    ):
        pass
