from decimal import Decimal
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from the environment or .env. Defaults match docker-compose.yml."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: str = (
        "postgresql+psycopg://shortstop:shortstop-local@localhost:5433/shortstop"
    )
    # The agent's own login. The first migration creates it with read-only grants.
    agent_database_url: str = (
        "postgresql+psycopg://shortstop_agent:shortstop-agent-local"
        "@localhost:5433/shortstop"
    )

    balancetrail_url: str = "http://localhost:8080"
    balancetrail_username: str = "analyst"
    balancetrail_password: SecretStr = SecretStr("change-me-now")

    # Everything that asks the model needs this. It can be a free key.
    gemini_api_key: SecretStr | None = None
    # The model with the most free requests a day.
    agent_model: str = "gemini-3.5-flash-lite"
    # How much it thinks: minimal, low, medium or high.
    agent_effort: Literal["minimal", "low", "medium", "high"] = "medium"
    # A free key allows about 15 a minute. This leaves some room.
    agent_calls_per_minute: int = Field(default=12, ge=1)
    # Dollars per million tokens on the paid plan. Thinking counts as output. A free key
    # pays nothing, but the limit on each run and the reports go by these.
    agent_input_price: Decimal = Decimal("0.30")
    agent_output_price: Decimal = Decimal("2.50")
