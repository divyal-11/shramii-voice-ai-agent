"""Contract validation tests for Codex-owned data artifacts (skips until present)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from shramii.rag.faq_rag import split_faq_markdown
from shramii.schemas import ExtractedVisitDetails

JSONL_PATH = Path("data/finetuning_samples.jsonl")
FAQ_PATH = Path("data/faq_and_prices.md")


@pytest.mark.skipif(not JSONL_PATH.exists(), reason="data/finetuning_samples.jsonl not found")
def test_finetuning_jsonl_matches_contract():
    lines = [ln for ln in JSONL_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 10, f"Expected exactly 10 JSONL lines, found {len(lines)}"

    langs: set[str] = set()
    for idx, line in enumerate(lines, start=1):
        obj = json.loads(line)
        assert "messages" in obj, f"Line {idx} missing 'messages'"
        roles = [m["role"] for m in obj["messages"]]
        assert roles == ["system", "user", "assistant"], f"Line {idx} unexpected roles: {roles}"
        parsed = json.loads(obj["messages"][2]["content"])
        validated = ExtractedVisitDetails.model_validate(parsed)
        langs.add(validated.language_detected.value)

    assert "en" in langs
    assert "hi" in langs


@pytest.mark.skipif(not FAQ_PATH.exists(), reason="data/faq_and_prices.md not found")
def test_faq_markdown_has_h2_sections():
    chunks = split_faq_markdown(FAQ_PATH.read_text(encoding="utf-8"))
    assert len(chunks) >= 5
