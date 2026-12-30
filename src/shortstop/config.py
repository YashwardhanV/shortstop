from decimal import Decimal

from pydantic import SecretStr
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

    # Only `shortstop-investigate` needs this.
    anthropic_api_key: SecretStr | None = None
    # Not CLAUDE_MODEL or CLAUDE_EFFORT: Claude Code sets names like those itself.
    agent_model: str = "claude-haiku-5-5"
    agent_effort: str = "medium"
    # Dollars per million tokens, for prompts up to 100,000 tokens. The agent's
    # lookups can't add up to more. Thinking counts as output.
    agent_input_price: Decimal = Decimal("0.10")
    agent_output_price: Decimal = Decimal("0.50")
