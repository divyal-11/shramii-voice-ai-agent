"""Environment-driven application settings matching docs/CONTRACT.md."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Canonical runtime configuration loaded from environment and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # LLM (Groq)
    GROQ_API_KEY: str | None = Field(default=None)
    GROQ_MODEL: str = Field(default="openai/gpt-oss-120b")
    GROQ_TIMEOUT_SECONDS: int = Field(default=30, ge=5, le=180)

    # LangSmith
    LANGSMITH_TRACING: bool = Field(default=True)
    LANGSMITH_ENDPOINT: str = Field(default="https://api.smith.langchain.com")
    LANGSMITH_API_KEY: str | None = Field(default=None)
    LANGSMITH_PROJECT: str = Field(default="shramii-voice-agent")

    # PostgreSQL
    POSTGRES_HOST: str = Field(default="localhost")
    POSTGRES_PORT: int = Field(default=5434, ge=1, le=65535)
    POSTGRES_DB: str = Field(default="shramii")
    POSTGRES_USER: str = Field(default="shramii")
    POSTGRES_PASSWORD: str = Field(default="shramii_dev_pass")
    POSTGRES_DSN: str | None = Field(default=None)

    # MongoDB
    MONGO_URI: str = Field(default="mongodb://localhost:27017")
    MONGO_DB_NAME: str = Field(default="shramii_agent")

    # Scheduling & calling policy
    SCHEDULE_DATE: str | None = Field(default=None)
    TIMEZONE: str = Field(default="Asia/Kolkata")
    MAX_DTMF_RETRIES: int = Field(default=2, ge=1, le=5)
    MAX_NO_ANSWER_RETRIES: int = Field(default=2, ge=1, le=5)

    # RAG
    EMBEDDING_MODEL: str = Field(
        default="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    )
    RAG_FAQ_PATH: Path = Field(default=Path("data/faq_and_prices.md"))
    RAG_MIN_SIMILARITY: float = Field(default=0.45, ge=0.0, le=1.0)

    # Runtime
    LOG_LEVEL: str = Field(default="INFO")

    @property
    def postgres_dsn(self) -> str:
        """Return explicit POSTGRES_DSN or assemble one from component fields."""
        if self.POSTGRES_DSN and self.POSTGRES_DSN.strip():
            return self.POSTGRES_DSN.strip()
        return (
            f"postgresql://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def target_schedule_date(self) -> date:
        """Resolve configured SCHEDULE_DATE or default to tomorrow in TIMEZONE."""
        if self.SCHEDULE_DATE and self.SCHEDULE_DATE.strip():
            return date.fromisoformat(self.SCHEDULE_DATE.strip())
        now_local = datetime.now(ZoneInfo(self.TIMEZONE))
        return now_local.date() + timedelta(days=1)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
