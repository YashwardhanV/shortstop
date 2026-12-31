import pytest
from pydantic import ValidationError

from oppslab.config import Settings


def test_a_live_razorpay_key_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_abc123")

    with pytest.raises(ValidationError, match="must start with rzp_test_"):
        Settings(_env_file=None)


def test_the_refusal_does_not_print_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_abc123")

    with pytest.raises(ValidationError) as refusal:
        Settings(_env_file=None)

    assert "abc123" not in str(refusal.value)


def test_a_test_key_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_abc123")

    assert Settings(_env_file=None).razorpay_key_id == "rzp_test_abc123"


def test_everything_else_runs_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)

    assert Settings(_env_file=None).razorpay_key_id is None
