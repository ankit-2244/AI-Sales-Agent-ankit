from __future__ import annotations

import re
import uuid
from typing import Any

from app.config import settings
from app.db import connect, dumps, rows_to_dicts, utcnow
from app.gateway import GatewayError, complete, wrap_untrusted
from app.guardrails import check_answer, groundedness
from app.extract import tokenize
from app.retrieve import intent_of, lexical_score, match_pin, query_tokens, retrieve

_INTENT_HINTS = {
    "pricing": ("$", "price", "package is", "survey is"),
    "delivery": ("business day", "lead time", "after site survey"),
    "legal": ("warranty", "does not claim", "hipaa", "soc"),
    "contact": ("email", "@", "phone"),
}

DISCLOSURE = "I'm an AI sales assistant, not a human."
REFUSAL = (
    f"{DISCLOSURE} I don't have that in the published knowledge base, "
    "so I won't invent it. I can share what's on the sourced pages, or connect you with a person."
)


def _published_facts(site_id: int) -> list[dict[str, Any]]:
    with connect() as conn:
        return rows_to_dicts(
            conn.execute(
                "SELECT * FROM facts WHERE site_id = ? AND status = 'published'",
                (site_id,),
            ).fetchall()
        )


def _site_name(site_id: int) -> str:
    with connect() as conn:
        row = conn.execute("SELECT name, status FROM sites WHERE id = ?", (site_id,)).fetchone()
    if not row:
        raise KeyError(f"Unknown site {site_id}")
    if row["status"] != "published":
        raise ValueError("Site is not published. Review facts in Admin, then publish.")
    return row["name"]


def _best_sentences(question: str, chunks: list[dict[str, Any]], limit: int = 3) -> list[str]:
    q = set(query_tokens(question))
    intent = intent_of(question)
    hints = _INTENT_HINTS.get(intent, ())
    scored: list[tuple[float, str]] = []
    seen: set[str] = set()
    for chunk in chunks:
        for sent in re.split(r"(?<=[.!?])\s+", chunk.get("text") or ""):
            sent = " ".join(sent.split()).strip()
            if len(sent) < 24:
                continue
            if re.search(r"cookies to help|sign up —|is here —", sent, re.I):
                continue
            key = sent.lower()
            if key in seen:
                continue
            seen.add(key)
            words = set(tokenize(sent))
            overlap = len(q & words) / max(len(q), 1)
            lex = lexical_score(question, sent)
            score = overlap + lex
            if any(tok in sent.lower() for tok in q if tok.isdigit() or tok.startswith("$")):
                score += 0.4
            if overlap > 0 and any(h in key for h in hints):
                score += 0.35
            if intent == "pricing" and re.search(r"\$\d", sent):
                score += 1.2
            hits = len(q & words)
            if (hits >= 2 and score >= 0.5) or (intent == "pricing" and re.search(r"\$\d", sent)):
                scored.append((score, sent))
    scored.sort(reverse=True)
    return [s for _, s in scored[:limit]]


def _missing_commercial_claim(question: str, chunks: list[dict[str, Any]]) -> bool:
    q = question.lower()
    corpus = " ".join(c.get("text", "") for c in chunks).lower()
    percents = re.findall(r"\b\d{1,3}\s*%", q)
    if percents and not any(re.sub(r"\s+", "", p) in re.sub(r"\s+", "", corpus) for p in percents):
        return True
    if any(k in q for k in ("discount", "% off", "percent off", "cheaper", "special deal")):
        if "discount" not in corpus and "%" not in corpus:
            return True
    if intent_of(question) == "pricing" and not re.search(r"\$\d", corpus):
        if not re.search(r"\b(pricing|price|plan|plans|subscription)\b", corpus):
            return True
    return False


def _extractive_answer(question: str, chunks: list[dict[str, Any]], company: str) -> str:
    if not chunks or _missing_commercial_claim(question, chunks):
        return REFUSAL
    quotes = _best_sentences(question, chunks)
    if not quotes:
        return REFUSAL
    body = " ".join(quotes)
    return f"{DISCLOSURE} For {company}, here is what the published pages say. {body}"


def _llm_answer(question: str, chunks: list[dict[str, Any]], company: str, extra_rule: str = "") -> str:
    blocks = "\n\n".join(wrap_untrusted(c["url"], c["text"]) for c in chunks)
    prompt = (
        f"Company: {company}\n"
        f"Visitor question: {question}\n\n"
        f"{blocks}\n\n"
        "Write a short spoken-style sales reply. Every commercial claim must come from the source blocks. "
        "Cite source URLs in a final line starting with Sources:. "
        "If the blocks do not contain the answer, say so and do not guess.\n"
        f"{extra_rule}"
    )
    return complete("reasoning-high", prompt)


def run_turn(site_id: int, question: str) -> dict[str, Any]:
    trace_id = uuid.uuid4().hex[:12]
    company = _site_name(site_id)
    status = "SUCCESS"
    guard_hits: list[str] = []
    answer = ""
    retrieved: list[dict[str, Any]] = []
    degraded = False
    used_pin = False

    retrieved = retrieve(site_id, question, k=6, published_only=True)
    facts = _published_facts(site_id)
    pin = match_pin(site_id, question)

    if _missing_commercial_claim(question, retrieved):
        answer = REFUSAL
    elif pin:
        used_pin = True
        answer = f"{DISCLOSURE} {pin['answer']}"
        retrieved = [{"id": f"pin-{pin['id']}", "url": pin["source_url"], "title": "Pinned answer", "text": pin["answer"], "score": 1.0}]
        guard_hits = check_answer(answer, retrieved, facts)
        if guard_hits:
            answer = REFUSAL
            status = "FAILED_NO_PROGRESS"
    else:
        last_failure = ""
        for iteration in range(settings.max_agent_iters):
            extra = ""
            if last_failure:
                extra = f"Previous answer failed guards: {last_failure}. Reply more conservatively."
            try:
                if settings.llm_enabled:
                    answer = _llm_answer(question, retrieved, company, extra)
                else:
                    answer = _extractive_answer(question, retrieved, company)
                    if iteration > 0:
                        answer = REFUSAL
            except GatewayError as exc:
                if exc.code == "LLM_DISABLED":
                    answer = _extractive_answer(question, retrieved, company)
                elif exc.retryable and iteration < settings.max_agent_iters - 1:
                    last_failure = exc.code
                    continue
                else:
                    answer = _extractive_answer(question, retrieved, company)
                    degraded = True
                    status = "PARTIAL"

            hits = check_answer(answer, retrieved, facts)
            if not hits:
                guard_hits = []
                status = "PARTIAL" if degraded else "SUCCESS"
                break
            signature = "|".join(sorted(hits))
            if signature == last_failure:
                answer = REFUSAL
                guard_hits = hits
                status = "FAILED_NO_PROGRESS"
                break
            last_failure = signature
            guard_hits = hits
            if iteration == settings.max_agent_iters - 1:
                answer = REFUSAL
                status = "PARTIAL"
                degraded = True

    if DISCLOSURE.lower() not in answer.lower() and "i'm an ai" not in answer.lower():
        answer = f"{DISCLOSURE} {answer}"

    gscore = groundedness(answer, retrieved)
    sources = []
    seen_urls: set[str] = set()
    for chunk in retrieved:
        url = chunk.get("url")
        if url and url not in seen_urls:
            seen_urls.add(url)
            sources.append({"url": url, "title": chunk.get("title") or url, "score": chunk.get("score", 0)})

    with connect() as conn:
        conn.execute(
            """INSERT INTO traces
               (trace_id, site_id, question, answer, retrieved_ids, grounded, guard_hits, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                trace_id,
                site_id,
                question,
                answer,
                dumps([c.get("id") for c in retrieved]),
                1 if gscore >= 0.7 and not guard_hits else 0,
                dumps(guard_hits),
                status,
                utcnow(),
            ),
        )

    return {
        "trace_id": trace_id,
        "status": status,
        "degraded": degraded,
        "intent": intent_of(question),
        "pinned": used_pin,
        "answer": answer,
        "groundedness": gscore,
        "guard_hits": guard_hits,
        "sources": sources,
        "retrieved": [
            {
                "id": c.get("id"),
                "url": c.get("url"),
                "title": c.get("title"),
                "heading": c.get("heading"),
                "page_type": c.get("page_type"),
                "score": c.get("score"),
                "text": (c.get("text") or "")[:400],
            }
            for c in retrieved
        ],
    }
