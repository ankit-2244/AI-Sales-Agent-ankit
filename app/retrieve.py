from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from app.db import connect, loads, rows_to_dicts
from app.extract import cosine, embed, tokenize

K_RRF = 60
STOP = {
    "a", "an", "the", "is", "are", "was", "were", "be", "to", "of", "and", "or",
    "in", "on", "for", "with", "what", "does", "do", "how", "can", "i", "you",
    "we", "me", "my", "your", "if", "it", "that", "this", "from", "at",
    "have", "has", "had", "our", "please", "login", "form",
}


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.docs = docs
        self.n = len(docs)
        self.df: Counter[str] = Counter()
        self.doc_len = [len(d) for d in docs]
        self.avgdl = (sum(self.doc_len) / self.n) if self.n else 0.0
        for doc in docs:
            self.df.update(set(doc))

    def idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        return math.log(1 + (self.n - df + 0.5) / (df + 0.5))

    def scores(self, query: list[str]) -> list[float]:
        out = [0.0] * self.n
        qset = [t for t in query if t]
        for i, doc in enumerate(self.docs):
            tf = Counter(doc)
            dl = self.doc_len[i] or 1
            score = 0.0
            for term in qset:
                if term not in tf:
                    continue
                freq = tf[term]
                denom = freq + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                score += self.idf(term) * (freq * (self.k1 + 1)) / denom
            out[i] = score
        return out


def intent_of(question: str) -> str:
    q = question.lower()
    if any(k in q for k in ("price", "cost", "how much", "discount", "quote", "$", "%", "off", "cheaper", "deal")):
        return "pricing"
    if any(k in q for k in ("deliver", "install", "when", "lead time", "schedule", "tomorrow")):
        return "delivery"
    if any(k in q for k in ("compliant", "hipaa", "soc", "gdpr", "iso", "legal", "warranty")):
        return "legal"
    if any(k in q for k in ("contact", "email", "phone", "call", "book", "demo")):
        return "contact"
    if any(k in q for k in ("product", "feature", "include", "model", "apex", "offer")):
        return "product"
    return "other"


def query_tokens(question: str) -> list[str]:
    return [t for t in tokenize(question) if t not in STOP and len(t) > 1]


def lexical_score(question: str, text: str) -> float:
    q = set(query_tokens(question))
    if not q:
        return 0.0
    d = set(tokenize(text))
    hit = len(q & d)
    return hit / len(q) + (0.35 if q <= d else 0.0)


def retrieve(site_id: int, question: str, k: int = 6, published_only: bool = True) -> list[dict[str, Any]]:
    with connect() as conn:
        if published_only:
            rows = conn.execute(
                "SELECT * FROM chunks WHERE site_id = ? AND published = 1",
                (site_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM chunks WHERE site_id = ?", (site_id,)).fetchall()
    chunks = rows_to_dicts(rows)
    if not chunks:
        return []

    q_tokens = query_tokens(question)
    q_vec = embed(" ".join(q_tokens) or question)
    bm25 = BM25([tokenize(c["text"]) for c in chunks])
    bm_scores = bm25.scores(q_tokens)
    vec_scores = [cosine(q_vec, loads(c["embedding"], [])) for c in chunks]
    lex_scores = [lexical_score(question, c["text"]) for c in chunks]

    bm_rank = _ranks(bm_scores)
    vec_rank = _ranks(vec_scores)
    lex_rank = _ranks(lex_scores)
    intent = intent_of(question)
    fused: list[tuple[float, int]] = []
    for i, chunk in enumerate(chunks):
        score = (
            1.0 / (K_RRF + bm_rank[i])
            + 1.0 / (K_RRF + vec_rank[i])
            + 1.4 / (K_RRF + lex_rank[i])
        )
        if chunk["page_type"] == intent:
            score += 0.08
        if intent == "pricing" and re.search(r"\$\d", chunk["text"]):
            score += 0.35
        if intent == "pricing" and "pricing" in (chunk.get("url") or "").lower():
            score += 0.2
        score += 0.08 * lex_scores[i]
        fused.append((score, i))
    fused.sort(reverse=True)
    picked = [i for _, i in fused]
    if intent == "pricing":
        priced = [i for i, c in enumerate(chunks) if re.search(r"\$\d", c["text"])]
        for i in priced:
            if i not in picked[:k]:
                picked.append(i)
        picked.sort(key=lambda i: (0 if re.search(r"\$\d", chunks[i]["text"]) else 1,))
    out = []
    for i in picked[:k]:
        item = dict(chunks[i])
        item["score"] = 0.0
        item.pop("embedding", None)
        out.append(item)
    return out


def match_pin(site_id: int, question: str) -> dict[str, Any] | None:
    q = set(tokenize(question))
    if not q:
        return None
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM pins WHERE site_id = ? AND active = 1",
            (site_id,),
        ).fetchall()
    best = None
    best_score = 0.0
    for row in rows:
        pin = dict(row)
        overlap = len(q & set(tokenize(pin["question"]))) / len(q)
        if overlap > best_score:
            best_score = overlap
            best = pin
    if best and best_score >= 0.55:
        return best
    return None


def _ranks(scores: list[float]) -> list[int]:
    order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    ranks = [0] * len(scores)
    for rank, i in enumerate(order, start=1):
        ranks[i] = rank
    return ranks
