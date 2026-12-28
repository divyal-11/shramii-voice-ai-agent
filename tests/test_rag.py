"""Unit tests for hybrid FAQ & price-list RAG with strict TC-07 abstention."""

from __future__ import annotations

from shramii.rag.faq_rag import FAQRetriever, split_faq_markdown
from shramii.test_scenarios import FALLBACK_MOCK_FAQ


def test_split_faq_markdown_on_h2():
    chunks = split_faq_markdown(FALLBACK_MOCK_FAQ)
    sections = [c.section for c in chunks]
    assert "Inspection and Visit Charges" in sections
    assert "Warranty and Spare Parts" in sections
    assert len(chunks) >= 5


def test_rag_answers_known_inspection_fee_question():
    retriever = FAQRetriever.from_markdown(FALLBACK_MOCK_FAQ, min_similarity=0.35)
    result = retriever.answer_question("What is the inspection fee?")
    assert result.matched is True
    assert result.escalated is False
    assert "299" in result.answer


def test_rag_answers_warranty_in_hindi():
    retriever = FAQRetriever.from_markdown(FALLBACK_MOCK_FAQ, min_similarity=0.35)
    result = retriever.answer_question("वारंटी कितने दिन की है?", language="hi")
    assert result.matched is True
    assert result.escalated is False
    assert "Warranty" in result.sources[0]


def test_rag_escalates_unknown_repair_cost_tc07():
    retriever = FAQRetriever.from_markdown(FALLBACK_MOCK_FAQ, min_similarity=0.35)
    result = retriever.answer_question("How much will the repair cost?", language="en")
    assert result.matched is False
    assert result.escalated is True
    assert "human" in result.answer.lower()
    assert "cannot confirm" in result.answer.lower()


def test_rag_escalates_unrelated_question():
    retriever = FAQRetriever.from_markdown(FALLBACK_MOCK_FAQ, min_similarity=0.45)
    result = retriever.answer_question("Do you sell solar panels in Mars?")
    assert result.matched is False
    assert result.escalated is True


def test_rag_escalates_part_quotes_and_unsupported_appliances():
    from pathlib import Path

    retriever = FAQRetriever.from_file(Path("data/faq_and_prices.md"), min_similarity=0.35)
    for q in [
        "What is the compressor replacement price?",
        "PCB change ka rate kya hai?",
        "How much for a new motor?",
        "Do you repair TVs?",
    ]:
        result = retriever.answer_question(q, language="en")
        assert result.matched is False, f"Should abstain for: {q} (got {result})"
        assert result.escalated is True

    # Ensure markdown bold asterisks & double periods are stripped from fee hints
    cost_res = retriever.answer_question("How much will the repair cost?", language="en")
    assert "**" not in cost_res.answer
    assert ").)." not in cost_res.answer

