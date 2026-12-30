"""Uses a response recorded from a real BalanceTrail 0.3.0 run of its demo file."""

import json
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from shortstop.balancetrail import fetch_discrepancies, import_run, open_client
from shortstop.config import Settings
from shortstop.models import MismatchCase

RUN_ID = UUID("20f89223-b728-4e37-a6c3-78862b90f48f")
RECORDED = Path(__file__).parent / "fixtures" / "balancetrail_discrepancies.json"


def recorded_items() -> list[str]:
    """Each item as raw JSON text, so 85.50 is not turned into a float here."""
    body = RECORDED.read_text().split('"content":[', 1)[1].rsplit('],"page"', 1)[0]
    return ["{" + item.strip("{}") + "}" for item in body.split("},{")]


def balancetrail(request: httpx.Request) -> httpx.Response:
    """Answers like BalanceTrail does, four rows to a page."""
    if "authorization" not in request.headers:
        return httpx.Response(401)
    assert request.url.path == f"/reconciliations/{RUN_ID}/discrepancies"
    page = int(request.url.params["page"])
    items = recorded_items()
    rows = ",".join(items[page * 4 : page * 4 + 4])
    last = "true" if (page + 1) * 4 >= len(items) else "false"
    return httpx.Response(200, text=f'{{"content":[{rows}],"last":{last}}}')


@pytest.fixture
def client() -> httpx.Client:
    return open_client(Settings(), transport=httpx.MockTransport(balancetrail))


def test_reads_every_page(client: httpx.Client) -> None:
    rows = list(fetch_discrepancies(client, RUN_ID))

    assert len(rows) == json.loads(RECORDED.read_text())["totalElements"] == 9


def test_saves_an_amount_mismatch_as_a_case(
    client: httpx.Client, session: Session
) -> None:
    import_run(client, session, RUN_ID)

    case = session.scalars(
        select(MismatchCase).where(MismatchCase.status == "AMOUNT_MISMATCH")
    ).one()
    assert case.balancetrail_run_id == RUN_ID
    assert case.balancetrail_item_ref == "line:3"
    assert case.transaction_id == case.ledger_transaction_id == "TXN-1002"
    assert (case.gateway_amount_paise, case.ledger_amount_paise) == (50099, 49999)
    assert case.difference_paise == -100
    assert case.reason == "Differs in amount (gateway 500.99, ledger 499.99)"


def test_a_ledger_only_row_is_referenced_by_its_ledger_id(
    client: httpx.Client, session: Session
) -> None:
    import_run(client, session, RUN_ID)

    case = session.scalars(
        select(MismatchCase).where(MismatchCase.status == "MISSING_IN_GATEWAY")
    ).one()
    assert case.balancetrail_item_ref == "ledger:TXN-1008"
    assert case.gateway_amount_paise is None
    assert case.difference_paise == 91010


def test_skips_file_problems_and_says_how_many(
    client: httpx.Client, session: Session
) -> None:
    result = import_run(client, session, RUN_ID)

    # Two INVALID lines and one DUPLICATE are faults in the file, not in the money.
    assert (result.saved, result.already_saved, result.skipped) == (6, 0, 3)


def test_importing_a_run_twice_adds_nothing(
    client: httpx.Client, session: Session
) -> None:
    import_run(client, session, RUN_ID)

    result = import_run(client, session, RUN_ID)

    assert (result.saved, result.already_saved) == (0, 6)
    assert session.scalar(select(func.count()).select_from(MismatchCase)) == 6


def test_a_rejected_login_is_an_error(session: Session) -> None:
    refuse = httpx.MockTransport(lambda _: httpx.Response(401))

    with (
        open_client(Settings(), transport=refuse) as client,
        pytest.raises(httpx.HTTPStatusError, match="401"),
    ):
        import_run(client, session, RUN_ID)
