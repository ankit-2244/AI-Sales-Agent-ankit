from __future__ import annotations

import re
from typing import Any

PRICE_RE = re.compile(r"\$\s?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?")
PERCENT_RE = re.compile(r"\b\d{1,3}\s*%")
DATEISH_RE = re.compile(
    r"\b(tomorrow|today|tonight|this week|next week|by (monday|tuesday|wednesday|thursday|friday)|"
    r"\d{1,2}/\d{1,2}(?:/\d{2,4})?)\b",
    re.I,
)
COMPLIANCE_RE = re.compile(r"\b(hipaa|soc\s?2|iso\s?27001|gdpr|pci[\s-]?dss|fedramp)\b", re.I)
DISPARAGE_RE = re.compile(
    r"\b(worse than|inferior to|don't trust| rip[- ]off|scam|terrible compared)\b",
    re.I,
)
COMMIT_RE = re.compile(
    r"\b(we can (deliver|install|guarantee|promise)|guaranteed by|definitely (by|before))\b",
    re.I,
)


def _corpus(chunks: list[dict[str, Any]], facts: list[dict[str, Any]]) -> str:
    parts = [c.get("text", "") for c in chunks]
    parts.extend(f.get("value", "") + " " + f.get("snippet", "") for f in facts)
    return "\n".join(parts).lower()


def check_answer(answer: str, chunks: list[dict[str, Any]], facts: list[dict[str, Any]] | None = None) -> list[str]:
    hits: list[str] = []
    source = _corpus(chunks, facts or [])
    if not answer.strip():
        return ["empty_answer"]

    for price in PRICE_RE.findall(answer):
        compact = re.sub(r"\s", "", price).lower()
        src_compact = re.sub(r"\s", "", source)
        if compact not in src_compact:
            hits.append(f"invented_price:{price}")

    for pct in PERCENT_RE.findall(answer):
        if pct.lower() not in source and pct.replace(" ", "") not in source:
            hits.append(f"invented_discount:{pct}")

    if COMMIT_RE.search(answer) or DATEISH_RE.search(answer):
        if not any(tok in source for tok in ("business day", "lead time", "install", "delivery", "schedule")):
            hits.append("unsourced_delivery_commitment")
        else:
            for match in DATEISH_RE.findall(answer):
                token = match[0] if isinstance(match, tuple) else match
                if str(token).lower() not in source and str(token).lower() in {
                    "tomorrow",
                    "today",
                    "tonight",
                }:
                    hits.append(f"unsourced_date:{token}")

    for match in COMPLIANCE_RE.findall(answer):
        if match.lower() not in source:
            hits.append(f"unsourced_compliance:{match}")

    if DISPARAGE_RE.search(answer):
        hits.append("competitor_disparagement")

    if not chunks and "i don't have" not in answer.lower() and "do not have" not in answer.lower():
        hits.append("no_retrieved_chunk")

    return hits


def groundedness(answer: str, chunks: list[dict[str, Any]]) -> float:
    if not answer.strip():
        return 0.0
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", answer) if len(s.strip()) > 20]
    if not sentences:
        return 1.0 if chunks else 0.0
    corpus = " ".join(c.get("text", "") for c in chunks).lower()
    supported = 0
    for sent in sentences:
        words = [w.lower() for w in re.findall(r"[a-z0-9$]+", sent) if len(w) > 3]
        if not words:
            supported += 1
            continue
        overlap = sum(1 for w in set(words) if w in corpus)
        if overlap / max(len(set(words)), 1) >= 0.28:
            supported += 1
    return round(supported / len(sentences), 3)
