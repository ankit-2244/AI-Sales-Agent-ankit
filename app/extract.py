from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Any

TOKEN_RE = re.compile(r"[a-z0-9$%./+-]+", re.I)
SENT_RE = re.compile(r"(?<=[.!?])\s+")
PRICE_RE = re.compile(r"\$\s?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?")
EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
PHONE_RE = re.compile(r"\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}")
EMBED_DIM = 256


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in TOKEN_RE.findall(text or "") if t.strip()]


def embed(text: str, dim: int = EMBED_DIM) -> list[float]:
    counts = Counter(tokenize(text))
    if not counts:
        return [0.0] * dim
    vec = [0.0] * dim
    for token, n in counts.items():
        digest = hashlib.md5(token.encode("utf-8")).hexdigest()
        idx = int(digest, 16) % dim
        sign = 1.0 if int(digest[8:10], 16) % 2 == 0 else -1.0
        vec[idx] += sign * (1.0 + math.log(n))
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    return float(sum(x * y for x, y in zip(a, b)))


def chunk_page(title: str, text: str, max_words: int = 160, overlap: int = 30) -> list[dict[str, str]]:
    raw = (text or "").strip()
    if not raw:
        return []

    blocks = re.split(r"\n{2,}", raw)
    chunks: list[dict[str, str]] = []
    buf: list[str] = []
    heading = title

    def flush() -> None:
        body = " ".join(buf).strip()
        if len(body.split()) >= 8:
            chunks.append({"heading": heading, "text": body})

    for block in blocks:
        line = " ".join(block.split())
        if not line:
            continue
        words = line.split()
        if len(words) <= 12 and line.endswith((":",)) or (len(words) <= 8 and line.istitle()):
            if buf:
                flush()
                buf = []
            heading = line.rstrip(":")
            continue
        buf.append(line)
        if len(" ".join(buf).split()) >= max_words:
            flush()
            tail = " ".join(buf).split()[-overlap:]
            buf = [" ".join(tail)] if tail else []
    if buf:
        flush()
    if not chunks:
        chunks.append({"heading": title, "text": raw[:1500]})
    return chunks


def extract_facts(url: str, page_type: str, title: str, text: str) -> list[dict[str, str]]:
    facts: list[dict[str, str]] = []
    seen: set[str] = set()
    sentences = [s.strip() for s in SENT_RE.split(text) if len(s.strip()) > 20]

    def add(field: str, value: str, snippet: str) -> None:
        key = f"{field}|{value.strip().lower()}"
        if key in seen or not value.strip():
            return
        seen.add(key)
        facts.append(
            {
                "field": field,
                "value": value.strip()[:400],
                "source_url": url,
                "snippet": snippet.strip()[:280],
            }
        )

    if page_type == "home" and title:
        add("company_name", re.sub(r"\s+[–|-].*$", "", title).strip(), title)

    for sent in sentences:
        prices = PRICE_RE.findall(sent)
        for price in prices:
            add("pricing", f"{price} — {sent}", sent)
        if EMAIL_RE.search(sent):
            add("contact_email", EMAIL_RE.search(sent).group(0), sent)
        if PHONE_RE.search(sent):
            add("contact_phone", PHONE_RE.search(sent).group(0), sent)
        low = sent.lower()
        if any(k in low for k in ("warranty", "guarantee")):
            add("warranty", sent, sent)
        if any(k in low for k in ("business day", "install", "lead time", "delivery")):
            add("delivery", sent, sent)
        if any(k in low for k in ("we offer", "includes", "designed for", "available in")):
            add("offering", sent, sent)
        if any(k in low for k in ("hipaa", "soc 2", "soc2", "iso 27001", "gdpr", "compliant")):
            add("compliance", sent, sent)

    if page_type == "product" and title:
        add("product", title, sentences[0] if sentences else title)

    return facts


def snippet_around(text: str, query: str, width: int = 220) -> str:
    low = text.lower()
    q = query.lower().strip()
    idx = low.find(q[:40]) if q else -1
    if idx < 0:
        words = [w for w in tokenize(query) if len(w) > 3]
        for w in words:
            idx = low.find(w)
            if idx >= 0:
                break
    if idx < 0:
        return text[:width].strip()
    start = max(0, idx - 60)
    end = min(len(text), idx + width)
    return text[start:end].strip()


def overlap_score(query: str, text: str) -> float:
    q = set(tokenize(query))
    d = set(tokenize(text))
    if not q:
        return 0.0
    return len(q & d) / len(q)
