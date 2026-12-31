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
        if body.get("entity") != "collection":
            raise UnclearError("the answer is not a list of disputes")
        # Razorpay leaves `items` out when there are none.
        items = body.get("items", [])
        if not isinstance(items, list) or len(items) >= PAGE or body.get("has_more"):
            raise UnclearError("the list of disputes can't be trusted to be complete")
        return items

    def dispute_status(self, dispute_id: str) -> str:
        return self.read_dispute(
            self.call("GET", f"/v1/disputes/{dispute_id}"), dispute_id
        )

    def accept_dispute(self, dispute_id: str) -> str:
        """Give the money back. There is no way to undo this."""
        body = self.call("POST", f"/v1/disputes/{dispute_id}/accept", json={})
        return self.read_dispute(body, dispute_id)

    def contest_dispute(
        self,
        dispute_id: str,
        amount_paise: int,
        summary: str,
        documents: dict[str, object],
        *,
        submit: bool,
    ) -> str:
        """Save a draft, which can still be changed, or submit it, which is final."""
        body = self.call(
            "PATCH",
            f"/v1/disputes/{dispute_id}/contest",
            json={
                "amount": amount_paise,
                "summary": summary,
                **documents,
                "action": "submit" if submit else "draft",
            },
        )
        return self.read_dispute(body, dispute_id)

    def upload(self, name: str, image: bytes) -> str:
        """Returns Razorpay's ID for the file."""
        body = self.call(
            "POST",
            "/v1/documents",
            data={"purpose": "dispute_evidence"},
            files={"file": (name, image, "image/png")},
        )
        if not isinstance(body.get("id"), str):
            raise UnclearError("the uploaded file got no ID")
        return str(body["id"])

    @staticmethod
    def read_dispute(body: dict[str, object], dispute_id: str) -> str:
        if body.get("id") != dispute_id or not isinstance(body.get("status"), str):
            raise UnclearError("the answer was about a different dispute")
        return str(body["status"])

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
