"""The fake must refuse what Razorpay refuses, or the other tests prove little."""

import httpx
import pytest

from shortstop.fake_razorpay import FAKE_KEY, FAKE_SECRET, FakeRazorpay, serve


@pytest.fixture
def fake() -> FakeRazorpay:
    return FakeRazorpay({"pay_1": 1_000})


@pytest.fixture
def client(fake: FakeRazorpay) -> httpx.Client:
    return httpx.Client(
        transport=fake.transport(),
        base_url="https://api.razorpay.com",
        auth=(FAKE_KEY, FAKE_SECRET),
    )


def refund(client: httpx.Client, amount: object, key: str = "") -> httpx.Response:
    return client.post(
        "/v1/payments/pay_1/refund",
        json={"amount": amount, "receipt": "r1"},
        headers={"X-Refund-Idempotency": key} if key else {},
    )


def test_refunds_and_lists_them(client: httpx.Client) -> None:
    made = refund(client, 400).json()

    listed = client.get("/v1/payments/pay_1/refunds").json()

    assert made["id"].startswith("rfnd_")
    assert (made["amount"], made["receipt"], made["status"]) == (400, "r1", "processed")
    assert listed == {"entity": "collection", "count": 1, "items": [made]}


@pytest.mark.parametrize("amount", [1_001, 0, -1, "400", 4.5])
def test_refuses_a_bad_amount(client: httpx.Client, amount: object) -> None:
    response = refund(client, amount)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST_ERROR"


def test_refuses_more_than_is_left(client: httpx.Client) -> None:
    refund(client, 700)

    assert refund(client, 301).status_code == 400
    assert refund(client, 300).status_code == 200


def test_the_same_key_gives_the_same_refund(
    client: httpx.Client, fake: FakeRazorpay
) -> None:
    first, again = (
        refund(client, 100, "key-0000001"),
        refund(client, 100, "key-0000001"),
    )

    assert first.json() == again.json()
    assert len(fake.refunds) == 1
    assert refund(client, 200, "key-0000001").status_code == 409


def test_refuses_a_wrong_secret_and_an_unknown_payment(client: httpx.Client) -> None:
    assert client.get("/v1/payments/pay_1/refunds", auth=("x", "y")).status_code == 401
    assert client.post("/v1/payments/pay_9/refund", json={"amount": 1}).is_error


def test_runs_as_a_real_server(
    fake: FakeRazorpay, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    with (
        serve(fake, port=0) as port,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}", auth=(FAKE_KEY, FAKE_SECRET)
        ) as client,
    ):
        assert refund(client, 100).status_code == 200
        assert client.get("/v1/payments/pay_1/refunds").json()["count"] == 1
