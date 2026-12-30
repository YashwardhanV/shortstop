from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from the environment or .env. Defaults match docker-compose.yml."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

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
