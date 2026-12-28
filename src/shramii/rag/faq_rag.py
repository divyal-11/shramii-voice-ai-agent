"""Hybrid FAQ & price-list RAG retriever with strict abstention for unknown repair quotes."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field
from rank_bm25 import BM25Okapi

from shramii.schemas import RAGLookupResult

# Lightweight bilingual token expansion so Hindi/Hinglish FAQ questions match English H2 sections.
_BILINGUAL_SYNONYMS: dict[str, list[str]] = {
    "खर्च": ["cost", "charge", "price", "fee"],
    "कीमत": ["cost", "price", "charge", "fee"],
    "पैसे": ["cost", "price", "charge", "fee"],
    "मरम्मत": ["repair", "fix"],
    "किराया": ["charge", "fee", "visit"],
    "वारंटी": ["warranty", "guarantee"],
    "रद्द": ["cancel", "cancellation"],
    "बदलना": ["reschedule", "change"],
    "समय": ["time", "slot", "hours"],
    "जलने": ["burning", "smoke", "safety"],
    "गंध": ["smell", "burning", "safety"],
    "धुआं": ["smoke", "burning", "safety"],
    "चिंगारी": ["spark", "safety"],
    "kitna": ["cost", "price", "charge", "fee", "how", "much"],
    "kitne": ["cost", "price", "charge", "fee"],
    "kharcha": ["cost", "price", "repair", "charge"],
    "daam": ["cost", "price", "charge"],
    "paisa": ["cost", "price", "charge", "fee"],
    "paise": ["cost", "price", "charge", "fee"],
    "rate": ["price", "cost", "charge"],
    "charge": ["charge", "fee", "inspection", "visit"],
    "fee": ["fee", "charge", "inspection", "visit"],
    "cost": ["cost", "price", "charge", "fee"],
    "price": ["price", "cost", "charge", "fee"],
    "cancel": ["cancel", "cancellation"],
    "reschedule": ["reschedule", "change", "slot"],
    "warranty": ["warranty", "spare", "parts"],
    "inspection": ["inspection", "visit", "fee", "charge"],
    "burning": ["burning", "smell", "safety", "hazard"],
    "smoke": ["smoke", "burning", "safety", "hazard"],
}

_PRICE_QUERY_KEYWORDS = (
    "cost",
    "price",
    "charge",
    "fee",
    "rate",
    "quote",
    "estimate",
    "kharcha",
    "kitna",
    "kitne",
    "daam",
    "paisa",
    "paise",
    "खर्च",
    "कीमत",
    "पैसे",
)

_REPAIR_QUOTE_PATTERNS = re.compile(
    r"("
    r"how\s+much\s+(?:will|does|is|for).*?(?:repair|fix|replace|service|cost|part|compressor|pcb|motor|coil|magnetron|gas|drum|thermostat|filter)"
    r"|repair\s+(?:cost|price|charge|estimate|quote|rate)"
    r"|(?:compressor|pcb|motor|coil|magnetron|gas\s+refill|spare\s*part|part|drum|thermostat|filter)(?:\s+replacement|\s+change)?\s*(?:ka\s+)?(?:cost|price|charge|rate|estimate|quote)"
    r"|exact\s+(?:cost|price|repair|quote)"
    r"|kitn[ae]\s+(?:kharcha|paisa|paise|lagega|hoga|cost|charge|rate)"
    r"|rate\s+kya"
    r"|cost\s+(?:of|to)\s+(?:repair|fix|replace)"
    r"|मरम्मत\s+का\s+खर्च|कितना\s+खर्च|कितने\s+पैसे|कीमत\s+क्या"
    r")",
    re.IGNORECASE,
)

_UNSUPPORTED_APPLIANCE_PATTERNS = re.compile(
    r"\b(?:tv|tvs|television|laptop|phone|mobile|dishwasher|chimney|blender|mixer|fan|cooler|solar)\b",
    re.IGNORECASE,
)

# Stopwords/question scaffolding ignored during offline lexical grounding check.
_GROUNDING_STOPWORDS = frozenset(
    {
        "a", "an", "the", "is", "are", "was", "were", "am", "be", "been", "being",
        "do", "does", "did", "can", "could", "will", "would", "shall", "should", "may", "might",
        "i", "me", "my", "you", "your", "we", "our", "they", "them", "their", "it", "its", "this", "that",
        "to", "of", "in", "on", "at", "for", "with", "by", "from", "about", "into", "if", "or", "and",
        "what", "when", "where", "which", "who", "whom", "how", "why", "give", "tell", "know", "please",
        "have", "has", "had", "get", "make", "pay", "need", "want", "any", "some", "much", "many",
        "kya", "hai", "hain", "ka", "ki", "ke", "mein", "se", "ko", "bhi", "ho", "hoga",
        "क्या", "है", "हैं", "का", "की", "के", "में", "से", "को", "कितने", "कितना", "दिन",
    }
)


def _offline_content_grounding_ratio(query: str, chunk_text: str) -> tuple[float, list[str]]:
    """Verify distinctive query terms actually appear in retrieved FAQ chunk (offline mode)."""
    raw_terms = [t.lower() for t in _TOKEN_RE.findall(query)]
    content_terms = [t for t in raw_terms if t not in _GROUNDING_STOPWORDS and len(t) >= 2]
    if not content_terms:
        return 0.0, []
    chunk_tokens = set(_tokenize(chunk_text))
    missing: list[str] = []
    matched = 0
    for term in content_terms:
        candidates = [term, *_BILINGUAL_SYNONYMS.get(term, [])]
        # Allow light plural/stem matching (e.g., "policy"/"policies", "charge"/"charges")
        found = any(
            c in chunk_tokens or any(ct.startswith(c[:5]) for ct in chunk_tokens if len(c) >= 5)
            for c in candidates
        )
        if found:
            matched += 1
        else:
            missing.append(term)
    return matched / len(content_terms), missing

_INSPECTION_ONLY_PATTERNS = re.compile(
    r"(inspection|visit|visiting|checkup|check-up|diagnosis|service)\s*(fee|charge|cost|price)",
    re.IGNORECASE,
)


def is_price_question(query: str | None) -> bool:
    """Shared pricing-intent check used by RAG node and Decision Agent."""
    if not query:
        return False
    lowered = query.lower()
    return any(k in lowered for k in _PRICE_QUERY_KEYWORDS)

_TOKEN_RE = re.compile(r"[\w\u0900-\u097F]+", re.UNICODE)


class GroundedFAQAnswer(BaseModel):
    """Structured LLM verification ensuring answers strictly come from retrieved FAQ chunks."""

    answered: bool = Field(
        description="True ONLY if the retrieved FAQ directly and completely answers the customer's question."
    )
    exact_info_missing: bool = Field(
        description="True if the customer asks for an exact repair cost/quote/fact that is NOT explicitly given in the FAQ."
    )
    answer: str = Field(
        description="Concise, helpful answer strictly grounded in the FAQ. If missing, state clearly that we don't know and will pass to a human."
    )
    cited_sections: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class FAQChunk:
    """Single H2-delimited FAQ/price-list section."""

    source_id: str
    section: str
    content: str

    @property
    def full_text(self) -> str:
        return f"{self.section}\n{self.content}".strip()


def _tokenize(text: str) -> list[str]:
    base_tokens = [tok.lower() for tok in _TOKEN_RE.findall(text)]
    expanded: list[str] = []
    for tok in base_tokens:
        expanded.append(tok)
        if tok in _BILINGUAL_SYNONYMS:
            expanded.extend(_BILINGUAL_SYNONYMS[tok])
    return expanded


def split_faq_markdown(markdown_text: str) -> list[FAQChunk]:
    """Split FAQ markdown into chunks on H2 ('## ') headings per docs/CONTRACT.md §10."""
    chunks: list[FAQChunk] = []
    current_section: str | None = None
    buffer: list[str] = []

    for line in markdown_text.splitlines():
        if line.startswith("## "):
            if current_section and "\n".join(buffer).strip():
                slug = re.sub(r"[^a-z0-9]+", "_", current_section.lower()).strip("_")
                chunks.append(
                    FAQChunk(
                        source_id=f"faq:{slug}",
                        section=current_section.strip(),
                        content="\n".join(buffer).strip(),
                    )
                )
            current_section = line[3:].strip()
            buffer = []
        elif current_section is not None:
            buffer.append(line)

    if current_section and "\n".join(buffer).strip():
        slug = re.sub(r"[^a-z0-9]+", "_", current_section.lower()).strip("_")
        chunks.append(
            FAQChunk(
                source_id=f"faq:{slug}",
                section=current_section.strip(),
                content="\n".join(buffer).strip(),
            )
        )
    return chunks


def is_unknown_repair_quote_question(query: str) -> bool:
    """Detect questions requesting an exact repair/part quote that fee-only FAQs cannot answer."""
    if _INSPECTION_ONLY_PATTERNS.search(query) and not _REPAIR_QUOTE_PATTERNS.search(query):
        return False
    return bool(_REPAIR_QUOTE_PATTERNS.search(query))


_RAG_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You answer customer FAQ questions for Shramii Home Appliance Repair using ONLY the provided FAQ sections.\n"
            "Rules:\n"
            "1. NEVER invent repair prices, part costs, discounts, or policies.\n"
            "2. If the customer asks 'How much will the repair cost?' (or any exact repair/part quote) and the FAQ only lists inspection/visit fees or says diagnosis is required, set answered=false and exact_info_missing=true.\n"
            "3. When exact_info_missing=true or answered=false, clearly say you cannot confirm the exact answer and are passing the request to a human specialist (you may briefly mention the standard inspection fee if present in the FAQ).\n"
            "4. Reply in the requested language code ('en', 'hi', or 'hinglish').",
        ),
        (
            "human",
            "Language: {language}\nCustomer question: {query}\n\nRetrieved FAQ sections:\n{context}",
        ),
    ]
)


class FAQRetriever:
    """Hybrid BM25 (+ optional SentenceTransformers multilingual) FAQ retriever."""

    def __init__(
        self,
        chunks: list[FAQChunk],
        *,
        min_similarity: float = 0.45,
        embedding_model_name: str | None = None,
        enable_dense: bool = False,
    ) -> None:
        if not chunks:
            raise ValueError("FAQ markdown produced zero H2 sections.")
        self.chunks = chunks
        self.min_similarity = min_similarity
        self._tokenized = [_tokenize(c.full_text) for c in chunks]
        self._bm25 = BM25Okapi(self._tokenized)

        self._embedder: Any = None
        self._chunk_embeddings: np.ndarray | None = None
        if enable_dense and embedding_model_name:
            try:
                from sentence_transformers import SentenceTransformer  # type: ignore

                self._embedder = SentenceTransformer(embedding_model_name)
                vecs = self._embedder.encode(
                    [c.full_text for c in chunks], normalize_embeddings=True
                )
                self._chunk_embeddings = np.asarray(vecs, dtype=np.float32)
            except Exception:
                # Graceful fallback to bilingual BM25 when sentence-transformers isn't installed.
                self._embedder = None
                self._chunk_embeddings = None

    @classmethod
    def from_markdown(
        cls,
        markdown_text: str,
        *,
        min_similarity: float = 0.45,
        embedding_model_name: str | None = None,
        enable_dense: bool = False,
    ) -> FAQRetriever:
        return cls(
            split_faq_markdown(markdown_text),
            min_similarity=min_similarity,
            embedding_model_name=embedding_model_name,
            enable_dense=enable_dense,
        )

    @classmethod
    def from_file(
        cls,
        path: Path,
        *,
        min_similarity: float = 0.45,
        embedding_model_name: str | None = None,
        enable_dense: bool = False,
    ) -> FAQRetriever:
        if not path.exists():
            raise FileNotFoundError(
                f"FAQ file not found at '{path}'. Ensure data/faq_and_prices.md exists."
            )
        return cls.from_markdown(
            path.read_text(encoding="utf-8"),
            min_similarity=min_similarity,
            embedding_model_name=embedding_model_name,
            enable_dense=enable_dense,
        )

    def retrieve(self, query: str, *, top_k: int = 3) -> list[tuple[FAQChunk, float]]:
        q_tokens = _tokenize(query)
        if not q_tokens:
            return []

        raw_bm25 = np.asarray(self._bm25.get_scores(q_tokens), dtype=np.float64)
        # Normalize BM25 smoothly to [0, 1] using soft saturation + overlap check
        max_bm25 = float(np.max(raw_bm25)) if raw_bm25.size else 0.0
        q_set = set(q_tokens)
        overlap_scores = np.array(
            [
                len(q_set.intersection(toks)) / max(1, len(q_set))
                for toks in self._tokenized
            ],
            dtype=np.float64,
        )
        if max_bm25 > 0.0:
            bm25_norm = 0.55 * np.array(
                [1.0 - math.exp(-max(0.0, float(s)) / 2.5) for s in raw_bm25]
            ) + 0.45 * overlap_scores
        else:
            bm25_norm = overlap_scores * 0.5

        if self._embedder is not None and self._chunk_embeddings is not None:
            q_vec = np.asarray(
                self._embedder.encode([query], normalize_embeddings=True)[0],
                dtype=np.float32,
            )
            dense_scores = np.clip(self._chunk_embeddings @ q_vec, 0.0, 1.0)
            combined = 0.55 * dense_scores + 0.45 * bm25_norm
        else:
            combined = bm25_norm

        ranked = sorted(
            [(self.chunks[i], float(combined[i])) for i in range(len(self.chunks))],
            key=lambda item: item[1],
            reverse=True,
        )
        return ranked[:top_k]

    def answer_question(
        self,
        query: str,
        *,
        language: str = "en",
        llm: Any | None = None,
        top_k: int = 3,
    ) -> RAGLookupResult:
        """Answer a customer question strictly from FAQ chunks, escalating if unknown."""
        hits = self.retrieve(query, top_k=top_k)
        best_score = hits[0][1] if hits else 0.0
        sources = [chunk.section for chunk, score in hits if score > 0.1]

        # Deterministic TC-07 guardrail: fee-only FAQs cannot quote exact repair costs.
        if is_unknown_repair_quote_question(query):
            fee_hint = self._extract_inspection_fee_hint(hits)
            return RAGLookupResult(
                query=query,
                matched=False,
                score=round(min(1.0, max(0.0, best_score)), 3),
                sources=sources,
                answer=_format_unknown_cost_message(language, fee_hint),
                escalated=True,
            )

        if not hits or best_score < self.min_similarity:
            return RAGLookupResult(
                query=query,
                matched=False,
                score=round(min(1.0, max(0.0, best_score)), 3),
                sources=sources,
                answer=_format_not_found_message(language),
                escalated=True,
            )

        top_chunks = [chunk for chunk, score in hits if score >= max(0.2, best_score * 0.65)]
        context = "\n\n".join(f"## {c.section}\n{c.content}" for c in top_chunks)

        # Offline guard: verify distinctive query terms are grounded in the top FAQ chunk.
        best_chunk = top_chunks[0]
        if llm is None:
            unsupported = _UNSUPPORTED_APPLIANCE_PATTERNS.search(query)
            if unsupported and unsupported.group(0).lower() not in context.lower():
                return RAGLookupResult(
                    query=query,
                    matched=False,
                    score=round(min(1.0, max(0.0, best_score)), 3),
                    sources=sources,
                    answer=_format_not_found_message(language),
                    escalated=True,
                )
            grounding_ratio, missing_terms = _offline_content_grounding_ratio(
                query, best_chunk.full_text
            )
            if grounding_ratio < 0.70:
                return RAGLookupResult(
                    query=query,
                    matched=False,
                    score=round(min(1.0, max(0.0, best_score)), 3),
                    sources=sources,
                    answer=_format_not_found_message(language),
                    escalated=True,
                )

        if llm is not None:
            structured_llm = llm.with_structured_output(GroundedFAQAnswer)
            chain = _RAG_PROMPT | structured_llm
            grounded: GroundedFAQAnswer = chain.invoke(
                {"language": language, "query": query, "context": context}
            )
            if grounded.exact_info_missing or not grounded.answered:
                return RAGLookupResult(
                    query=query,
                    matched=False,
                    score=round(min(1.0, max(0.0, best_score)), 3),
                    sources=grounded.cited_sections or [c.section for c in top_chunks],
                    answer=grounded.answer,
                    escalated=True,
                )
            return RAGLookupResult(
                query=query,
                matched=True,
                score=round(min(1.0, max(0.0, best_score)), 3),
                sources=grounded.cited_sections or [c.section for c in top_chunks],
                answer=grounded.answer,
                escalated=False,
            )

        # Deterministic offline answer using top matching FAQ section.
        summary_lines = [
            ln.strip(" -*") for ln in best_chunk.content.splitlines() if ln.strip()
        ]
        answer = " ".join(summary_lines[:3])
        return RAGLookupResult(
            query=query,
            matched=True,
            score=round(min(1.0, max(0.0, best_score)), 3),
            sources=[best_chunk.section],
            answer=answer,
            escalated=False,
        )

    @staticmethod
    def _extract_inspection_fee_hint(
        hits: list[tuple[FAQChunk, float]]
    ) -> str | None:
        for chunk, _ in hits:
            if re.search(r"(inspection|visit|fee|charge)", chunk.full_text, re.IGNORECASE):
                for line in chunk.content.splitlines():
                    if re.search(r"(inr|rs\.?|₹)\s*\d+", line, re.IGNORECASE):
                        cleaned = line.strip(" -*").replace("**", "").rstrip(".")
                        return cleaned
        return None


def _format_unknown_cost_message(language: str, fee_hint: str | None) -> str:
    hint_suffix_en = f" ({fee_hint})" if fee_hint else ""
    if language == "hi":
        base = "माफ़ कीजिए, मैं मरम्मत का सटीक खर्च नहीं बता सकता क्योंकि यह जांच के बाद तय होता है। मैं आपका अनुरोध एक ह्यूमन स्पेशलिस्ट को पास कर रहा हूँ।"
        return f"{base} {fee_hint}" if fee_hint else base
    if language == "hinglish":
        base = "Sorry, exact repair cost main abhi confirm nahi kar sakta — woh on-site diagnosis ke baad hi pata chalega. Main yeh request human specialist ko pass kar raha hoon."
        return f"{base} {fee_hint}" if fee_hint else base
    return (
        f"I cannot confirm the exact repair cost from our FAQ/price list because it requires on-site diagnosis{hint_suffix_en}. "
        "I am passing this request to a human specialist who will follow up with you."
    )


def _format_not_found_message(language: str) -> str:
    if language == "hi":
        return "माफ़ कीजिए, मेरे पास इस सवाल का सटीक उत्तर उपलब्ध नहीं है। मैं इसे हमारे ह्यूमन सपोर्ट एजेंट को पास कर रहा हूँ।"
    if language == "hinglish":
        return "Sorry, is sawal ka exact answer mere FAQ mein nahi hai. Main yeh human support agent ko pass kar raha hoon."
    return (
        "I don't have the answer to that question in our FAQ and price list. "
        "I am passing your request to a human specialist who can help."
    )
