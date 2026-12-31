from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


def _test_key_only(key: str) -> str:
    if not key.startswith("rzp_test_"):
        raise ValueError("RAZORPAY_KEY_ID must start with rzp_test_, never a live key")
    return key


class Settings(BaseSettings):
    """Read from the environment or .env. Defaults match docker-compose.yml."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        # A refused key must not end up in a log.
        hide_input_in_errors=True,
    )

    database_url: str = (
        "postgresql+psycopg://oppslab:oppslab-local@localhost:5434/oppslab"
    )
    # The agent's own login. The first migration creates it with read-only grants.
    agent_database_url: str = (
        "postgresql+psycopg://oppslab_agent:oppslab-agent-local@localhost:5434/oppslab"
    )

    # Only `oppslab-disputes` needs these. The agent never gets them.
    razorpay_key_id: Annotated[str, AfterValidator(_test_key_only)] | None = None
    razorpay_key_secret: SecretStr = SecretStr("")

    # Only `oppslab-review` and `oppslab-score` need this.
    anthropic_api_key: SecretStr | None = None
    # The same model as Shortstop's agent.
    agent_model: str = "claude-haiku-5-5"
    agent_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    # Dollars per million tokens, for prompts up to 100,000 tokens. No case file comes
    # near that. Thinking counts as output.
    agent_input_price: Decimal = Decimal("0.10")
    agent_output_price: Decimal = Decimal("0.50")
