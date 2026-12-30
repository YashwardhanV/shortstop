"""Talks to Razorpay in test mode. Only the executor may import this.

The key has its own settings and its own file, so the agent's program never holds it.
"""

from dataclasses import dataclass

import httpx
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

TEST_KEY = "rzp_test_"
PAGE = 100


class ExecutorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env.executor", extra="ignore", hide_input_in_errors=True
    )

    razorpay_key_id: str
    razorpay_key_secret: SecretStr
    razorpay_url: str = "https://api.razorpay.com"

    @field_validator("razorpay_key_id")
    @classmethod
    def only_test_money(cls, key: str) -> str:
        if not key.startswith(TEST_KEY):
            raise ValueError(f"the key must start with {TEST_KEY}")
        return key


class RefusedError(Exception):
    """Razorpay looked at the refund and said no."""


class UnclearError(Exception):
    """No usable answer. The refund may or may not have been made."""


class KeyRefusedError(Exception):
    """Razorpay didn't accept the key, so it did nothing."""


@dataclass(frozen=True)
class RefundMade:
    id: str
    status: str


class Razorpay:
    def __init__(
        self, settings: ExecutorSettings, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.http = httpx.Client(
            base_url=settings.razorpay_url,
            auth=(
                settings.razorpay_key_id,
                settings.razorpay_key_secret.get_secret_value(),
            ),
            transport=transport,
            timeout=30,
        )

    def refund(self, payment_id: str, amount_paise: int, receipt: str) -> RefundMade:
        """Ask for a refund. Using the same receipt again can't make a second one."""
        body = self.call(
            "POST",
            f"/v1/payments/{payment_id}/refund",
            json={"amount": amount_paise, "speed": "normal", "receipt": receipt},
            headers={"X-Refund-Idempotency": receipt},
        )
        return self.read(body, payment_id, amount_paise, receipt)

    def find_refund(
        self, payment_id: str, amount_paise: int, receipt: str
    ) -> RefundMade | None:
        """Look for a refund that we may have made already."""
        body = self.call(
            "GET", f"/v1/payments/{payment_id}/refunds", params={"count": PAGE}
        )
        items = body.get("items")
        if not isinstance(items, list) or len(items) >= PAGE:
            raise UnclearError("the list of refunds can't be trusted to be complete")
        for item in items:
            if isinstance(item, dict) and item.get("receipt") == receipt:
                return self.read(item, payment_id, amount_paise, receipt)
        return None

    def list_disputes(self) -> list[object]:
        body = self.call("GET", "/v1/disputes", params={"count": PAGE})
        items = body.get("items")
        if not isinstance(items, list) or len(items) >= PAGE:
            raise UnclearError("the list of disputes can't be trusted to be complete")
        return items

    def call(self, method: str, path: str, **options: object) -> dict[str, object]:
        try:
            response = self.http.request(method, path, **options)  # type: ignore[arg-type]
        except httpx.HTTPError as error:
            raise UnclearError(type(error).__name__) from error
        if response.status_code in (401, 403):
            raise KeyRefusedError(f"Razorpay answered {response.status_code}")
        if response.status_code in (400, 404, 422):
            raise RefusedError(f"Razorpay answered {response.status_code}")
        try:
            body = response.json()
        except ValueError as error:
            raise UnclearError("the answer was not JSON") from error
        if response.status_code != 200 or not isinstance(body, dict):
            raise UnclearError(f"Razorpay answered {response.status_code}")
        return body

    @staticmethod
    def read(
        body: dict[str, object], payment_id: str, amount_paise: int, receipt: str
    ) -> RefundMade:
        """Only believe an answer that is about exactly the refund we asked for."""
        same = (body.get("payment_id"), body.get("amount"), body.get("receipt")) == (
            payment_id,
            amount_paise,
            receipt,
        )
        if not same or not isinstance(body.get("id"), str):
            raise UnclearError("the answer was about a different refund")
        return RefundMade(str(body["id"]), str(body.get("status")))
