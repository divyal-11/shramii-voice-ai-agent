"""Groq LLM factory and LangSmith environment configuration."""

from __future__ import annotations

import os
from typing import Any

from langchain_groq import ChatGroq

from shramii.config import Settings, get_settings


def configure_langsmith(settings: Settings | None = None) -> bool:
    """Apply LangSmith tracing environment variables.

    Returns True when tracing is enabled with a non-empty API key.
    """
    cfg = settings or get_settings()
    if cfg.LANGSMITH_TRACING and cfg.LANGSMITH_API_KEY:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGSMITH_API_KEY"] = cfg.LANGSMITH_API_KEY
        os.environ["LANGCHAIN_API_KEY"] = cfg.LANGSMITH_API_KEY
        os.environ["LANGSMITH_ENDPOINT"] = cfg.LANGSMITH_ENDPOINT
        os.environ["LANGCHAIN_ENDPOINT"] = cfg.LANGSMITH_ENDPOINT
        os.environ["LANGSMITH_PROJECT"] = cfg.LANGSMITH_PROJECT
        os.environ["LANGCHAIN_PROJECT"] = cfg.LANGSMITH_PROJECT
        return True
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    return False


def get_chat_model(
    settings: Settings | None = None,
    *,
    temperature: float = 0.0,
    model: str | None = None,
    max_retries: int = 1,
) -> Any:
    """Create a configured ChatGroq client for LangChain structured output calls."""
    cfg = settings or get_settings()
    if not cfg.GROQ_API_KEY or "your_" in cfg.GROQ_API_KEY.lower():
        raise RuntimeError(
            "GROQ_API_KEY is missing or still set to a placeholder in .env."
        )
    configure_langsmith(cfg)
    return ChatGroq(
        api_key=cfg.GROQ_API_KEY,
        model=model or cfg.GROQ_MODEL,
        temperature=temperature,
        timeout=cfg.GROQ_TIMEOUT_SECONDS,
        max_retries=max_retries,
    )
