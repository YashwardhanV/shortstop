"""Uses the test-mode responses printed in Razorpay's API reference.

https://razorpay.com/docs/api/disputes/fetch-all and .../fetch, read on 30 December
2026. Only the long `lifecycle` history was cut. They differ from the SDK's examples:
the count is a string, and `amount_deducted` is missing when nothing was taken.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from oppslab.config import Settings
from oppslab.models import Dispute
from oppslab.razorpay import fetch_disputes, main, open_client, save_disputes

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "razorpay_disputes.json").read_text())
WITH_REASON = json.loads((FIXTURES / "razorpay_dispute.json").read_text())

SETTINGS = Settings(
    _env_file=None,
    razorpay_key_id="rzp_test_abc123",
    razorpay_key_secret=SecretStr("secret"),
)


def razorpay(
    items: list[dict[str, object]], page_size: int = 2
) -> Callable[[httpx.Request], httpx.Response]:
    """Answers like Razorpay does, but never with more than `page_size` disputes."""

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET", "reading must never change a dispute"
        assert str(request.url).startswith("https://api.razorpay.com/v1/disputes")
        if "authorization" not in request.headers:
            return httpx.Response(401)
        skip = int(request.url.params["skip"])
        size = min(page_size, int(request.url.params["count"]))
        rows = items[skip : skip + size]
        body: dict[str, object] = {
            "entity": "collection",
            "has_more": skip + size < len(items),
        }
        # Razorpay leaves both out when the list is empty.
        if rows:
            body |= {"count": str(len(rows)), "items": rows}
        return httpx.Response(200, json=body)

    return answer


def client_for(items: list[dict[str, object]]) -> httpx.Client:
    return open_client(SETTINGS, transport=httpx.MockTransport(razorpay(items)))


def test_reads_every_page() -> None:
    with client_for(RECORDED["items"]) as client:
        rows = list(fetch_disputes(client))

    assert [row.id for row in rows] == [item["id"] for item in RECORDED["items"]]
    assert len(rows) == 5


def test_an_account_with_no_disputes_gives_an_empty_list() -> None:
    with client_for([]) as client:
        assert list(fetch_disputes(client)) == []


def test_a_refused_key_is_an_error_not_an_empty_list() -> None:
    refuse = httpx.MockTransport(lambda _: httpx.Response(401))

    with (
        open_client(SETTINGS, transport=refuse) as client,
        pytest.raises(httpx.HTTPStatusError),
    ):
        list(fetch_disputes(client))


def test_no_client_without_a_key() -> None:
    with pytest.raises(ValueError, match="RAZORPAY_KEY_ID"):
        open_client(Settings(_env_file=None, razorpay_key_id=None))


def test_the_command_says_which_key_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RAZORPAY_KEY_ID", "")

    with pytest.raises(SystemExit, match="RAZORPAY_KEY_ID"):
        main()


def test_saves_what_razorpay_sent(session: Session) -> None:
    with client_for(RECORDED["items"]) as client:
        saved = save_disputes(session, fetch_disputes(client))

    dispute = session.get_one(Dispute, "disp_U7AmYWJp7UD63e")
    assert saved == 5
    assert dispute.payment_id == "pay_U7AhRHyDOIgI3Z"
    assert (dispute.amount_paise, dispute.currency) == (50000, "INR")
    assert dispute.amount_deducted_paise == 0
    assert (dispute.status, dispute.phase) == ("won", "arbitration")
    assert dispute.reason_code == "authorization_noncompliance"
    assert dispute.created_at == datetime.fromtimestamp(1796213351, UTC)
    assert dispute.respond_by == datetime.fromtimestamp(1796818150, UTC)


def test_an_amount_already_taken_is_kept(session: Session) -> None:
    with client_for(RECORDED["items"]) as client:
        save_disputes(session, fetch_disputes(client))

    dispute = session.get_one(Dispute, "disp_U7TERxt1ydD3jn")
    assert dispute.amount_deducted_paise == 100


def test_the_network_and_its_code_are_saved_for_the_rulebook(session: Session) -> None:
    with client_for([WITH_REASON]) as client:
        save_disputes(session, fetch_disputes(client))

    dispute = session.get_one(Dispute, WITH_REASON["id"])
    assert (dispute.network, dispute.gateway_code) == ("Discover", "AT")


def test_reading_again_updates_the_status_and_adds_nothing(session: Session) -> None:
    dispute_id = RECORDED["items"][0]["id"]
    now_lost = {**RECORDED["items"][0], "status": "lost", "amount_deducted": 100}

    for items in ([RECORDED["items"][0]], [now_lost]):
        with client_for(items) as client:
            save_disputes(session, fetch_disputes(client))
    session.expire_all()

    dispute = session.get_one(Dispute, dispute_id)
    assert (dispute.status, dispute.amount_deducted_paise) == ("lost", 100)
    assert session.scalar(select(func.count()).select_from(Dispute)) == 1
