"""A visitor's files: what is read, what is refused, and what doesn't match."""

import pytest

from shortstop.uploads import (
    MAX_BYTES,
    MAX_CASES,
    MAX_ROWS,
    ONLY_IN_BOOKS,
    FileProblem,
    Upload,
    close,
    match,
    read_books,
    read_report,
)

REPORT = "entity_id,type,amount,fee,settlement_id,settled_at,payment_id,order_id\n"
BOOKS = "reference,type,amount,date\n"
FIRST, LATER = "setl_1,2026-10-05", "setl_2,2026-10-06"


def compare(report: str, books: str, settlement: str = "setl_1") -> Upload:
    return match(
        read_report((REPORT + report).encode()),
        read_books((BOOKS + books).encode()),
        settlement,
    )


def paid(name: str, rupees: int = 1000, settled: str = FIRST) -> str:
    return f"{name},payment,{rupees},20,{settled},,\n"


def sold(name: str, rupees: int = 1000, day: str = "2026-10-03") -> str:
    return f"{name},PAYMENT,{rupees},{day}\n{name},FEE,-20,{day}\n"


def test_a_payment_that_matches_is_only_counted() -> None:
    upload = compare(paid("pay_aaaaaaaa"), sold("pay_aaaaaaaa"))

    assert (upload.matched, upload.cases, upload.left_out) == (1, [], [])


def test_a_missing_fee_is_a_difference_to_the_paisa() -> None:
    upload = compare(paid("pay_aaaaaaaa"), "pay_aaaaaaaa,PAYMENT,1000,2026-10-03\n")

    (case,) = upload.cases
    assert case.status == "AMOUNT_MISMATCH"
    assert (case.gateway_amount_paise, case.ledger_amount_paise) == (98_000, 100_000)
    assert case.settlement_id == "setl_1"


def test_a_refund_in_the_same_settlement_counts() -> None:
    refund = f"rfnd_1,refund,300,,{FIRST},pay_aaaaaaaa,\n"

    upload = compare(paid("pay_aaaaaaaa") + refund, sold("pay_aaaaaaaa"))

    (case,) = upload.cases
    assert case.gateway_amount_paise == 68_000
    assert [r.amount_paise for r in upload.refunds] == [30_000]


def test_a_mistyped_reference_is_one_case_and_not_two() -> None:
    upload = compare(paid("pay_aaaaXaaa"), sold("pay_aaaaYaaa"))

    (case,) = upload.cases
    assert case.status == "MISSING_IN_LEDGER"
    assert [payment.id for payment in upload.payments] == ["pay_aaaaXaaa"]


def test_short_ids_that_look_alike_are_not_called_a_typo() -> None:
    upload = compare(paid("P1"), sold("P2"))

    assert {case.status for case in upload.cases} == {
        "MISSING_IN_LEDGER",
        "MISSING_IN_GATEWAY",
    }


def test_a_sale_that_came_with_the_next_settlement_is_missing_here() -> None:
    upload = compare(
        paid("pay_aaaaaaaa") + paid("pay_late0000", settled=LATER),
        sold("pay_aaaaaaaa") + sold("pay_late0000"),
    )

    (case,) = upload.cases
    assert case.status == "MISSING_IN_GATEWAY"
    assert case.ledger_transaction_id == "pay_late0000"


def test_a_newer_sale_is_not_due_yet() -> None:
    upload = compare(
        paid("pay_aaaaaaaa") + paid("pay_next0000", settled=LATER),
        sold("pay_aaaaaaaa") + sold("pay_next0000", day="2026-10-04"),
    )

    assert upload.cases == []


def test_a_sale_from_an_earlier_settlement_is_not_missing() -> None:
    upload = compare(
        paid("pay_aaaaaaaa") + paid("pay_next0000", settled=LATER),
        sold("pay_aaaaaaaa") + sold("pay_next0000", day="2026-10-04"),
        settlement="setl_2",
    )

    assert (upload.matched, upload.cases) == (1, [])


def test_a_payment_that_only_the_books_know_is_marked_as_that() -> None:
    upload = compare(
        paid("pay_aaaaaaaa"), sold("pay_aaaaaaaa") + sold("pay_never000", 500)
    )

    (case,) = upload.cases
    assert case.status == "MISSING_IN_GATEWAY"
    (invented,) = [p for p in upload.payments if p.id == "pay_never000"]
    assert invented.status == ONLY_IN_BOOKS


def test_accounts_are_only_compared_when_the_report_has_them() -> None:
    header = "entity_id,type,amount,settlement_id,settled_at,account_number\n"
    books = b"reference,type,amount,date,account_number\npay_a,PAYMENT,9,2026-10-03,B\n"

    def statuses(account: str) -> list[str]:
        report = f"{header}pay_a,payment,9,{FIRST},{account}\n".encode()
        found = match(read_report(report), read_books(books), "setl_1")
        return [case.status for case in found.cases]

    assert statuses("A") == ["ACCOUNT_MISMATCH"]
    assert statuses("B") == []
    assert statuses("") == []


def test_what_is_left_out_is_said() -> None:
    old_refund = f"rfnd_1,refund,300,,{FIRST},pay_from_september,\n"
    nameless = f"adj_1,adjustment,5,,{FIRST},,\n"

    upload = compare(paid("pay_aaaaaaaa") + old_refund + nameless, sold("pay_aaaaaaaa"))

    assert upload.cases == []
    assert len(upload.left_out) == 2


def test_only_the_largest_differences_are_taken() -> None:
    rows = "".join(paid(f"P{n}", 100 + n) for n in range(MAX_CASES + 5))

    upload = compare(rows, sold("Q", day="2027-01-01"))

    assert len(upload.cases) == MAX_CASES
    assert upload.cases[0].transaction_id == f"P{MAX_CASES + 4}"
    assert "largest" in upload.left_out[0]


def test_spreadsheet_habits_are_understood() -> None:
    report = (
        "\ufeffEntity ID,Type,Amount,Settlement ID,Settled At\r\n"
        'pay_a,Payment,"₹1,00,000.50",setl_1,05/10/2026 10:30\r\n,,,,\r\n'
    )

    (line,) = read_report(report.encode()).lines

    assert line.amount == 10_000_050
    assert line.settled_at is not None
    assert line.settled_at.isoformat() == "2026-10-05T05:00:00+00:00"


@pytest.mark.parametrize(
    "row",
    [
        f"pay_a,payment,NaN,,{FIRST},,",
        f"pay_a,payment,1e30,,{FIRST},,",
        f"pay_a,payment,1.005,,{FIRST},,",
        f"pay_a,payment,,,{FIRST},,",
        f"pay_a,payment,0,,{FIRST},,",
        f"pay_a,payment,10,-1,{FIRST},,",
        f"pay_a,gift,10,,{FIRST},,",
        f",payment,10,,{FIRST},,",
        f"{'x' * 65},payment,10,,{FIRST},,",
        f"pay\x00a,payment,10,,{FIRST},,",
        "pay_a,payment,10,,setl_1,yesterday,,",
        "pay_a,payment,10,,setl_1,0001-01-01,,",
        "pay_a,payment,10,,,2026-10-05,,",
        f"pay_a,payment,10,,{FIRST},,\npay_a,payment,10,,{FIRST},,",
    ],
)
def test_a_row_that_makes_no_sense_is_refused(row: str) -> None:
    with pytest.raises(FileProblem):
        read_report((REPORT + row).encode())


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"\xff\xfe\x00",
        b"a,b\n1,2\n",
        BOOKS.encode(),
        b"x" * (MAX_BYTES + 1),
        (BOOKS + "p,PAYMENT,1,2026-10-03\n" * (MAX_ROWS + 1)).encode(),
    ],
)
def test_a_file_that_is_no_use_is_refused(content: bytes) -> None:
    with pytest.raises(FileProblem):
        read_books(content)


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("abcd", "abcd", True),
        ("abcd", "abdc", True),
        ("abcd", "ab", True),
        ("abcd", "a", False),
        ("abcdef", "abcxyz", False),
    ],
)
def test_close_means_two_edits_at_most(a: str, b: str, expected: bool) -> None:
    assert close(a, b) is expected


@pytest.mark.parametrize("day", ["9999-12-31T23:59:59+00:00", "0001-01-01"])
def test_a_date_at_either_end_of_the_calendar_is_refused(day: str) -> None:
    """It fits as it is, and no longer fits once it is moved to India or back."""
    with pytest.raises(FileProblem, match="not a date"):
        read_books(f"{BOOKS}pay_aaaaaaaa,PAYMENT,1000,{day}\n".encode())
    with pytest.raises(FileProblem, match="not a date"):
        read_report(f"{REPORT}pay_1,payment,1000,20,setl_1,{day},,\n".encode())
