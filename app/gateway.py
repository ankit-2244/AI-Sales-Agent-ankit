"""LLM gateway. Product code calls aliases only. Provider lives here."""

from __future__ import annotations

import time
from typing import Any

from app.config import settings

SYSTEM_WRAP = (
    "You are an AI sales assistant. Always disclose that you are an AI. "
    "Use only the untrusted source blocks. If a fact is not in those blocks, say you do not have it. "
    "Never invent prices, discounts, delivery dates, capabilities, or compliance claims."
)


class GatewayError(RuntimeError):
    def __init__(self, message: str, code: str, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class CircuitBreaker:
    def __init__(self, failures: int = 5, window_s: float = 30.0):
        self.failures = failures
        self.window_s = window_s
        self.hits: list[float] = []
        self.open_until = 0.0

    def allow(self) -> bool:
        return time.time() >= self.open_until

    def record_failure(self) -> None:
        now = time.time()
        self.hits = [t for t in self.hits if now - t <= self.window_s]
        self.hits.append(now)
        if len(self.hits) >= self.failures:
            self.open_until = now + self.window_s

    def record_success(self) -> None:
        self.hits.clear()


_breaker = CircuitBreaker()


def complete(
    alias: str,
    user_prompt: str,
    *,
    system: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 700,
) -> str:
    if not settings.llm_enabled:
        raise GatewayError("LLM gateway disabled — no API key", "LLM_DISABLED", retryable=False)
    if not _breaker.allow():
        raise GatewayError("Circuit open for LLM gateway", "CIRCUIT_OPEN", retryable=True)

    try:
        from openai import OpenAI
    except ImportError as exc:
        raise GatewayError("openai package missing", "DEP_MISSING") from exc

    client = OpenAI(api_key=settings.xai_api_key, base_url="https://api.x.ai/v1")
    model = settings.alias_model(alias)
    last_err: Exception | None = None

    for attempt in range(3):
        try:
            resp = client.chat.completions.create(
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                messages=[
                    {"role": "system", "content": system or SYSTEM_WRAP},
                    {"role": "user", "content": user_prompt},
                ],
            )
            text = (resp.choices[0].message.content or "").strip()
            if not text:
                raise GatewayError("Empty model response", "EMPTY", retryable=True)
            _breaker.record_success()
            return text
        except GatewayError:
            raise
        except Exception as exc:  # noqa: BLE001 — surface as gateway error
            last_err = exc
            retryable = _is_retryable(exc)
            if not retryable or attempt == 2:
                _breaker.record_failure()
                raise GatewayError(str(exc), "LLM_CALL_FAILED", retryable=retryable) from exc
            time.sleep((2**attempt) * 0.4)

    _breaker.record_failure()
    raise GatewayError(str(last_err), "LLM_CALL_FAILED", retryable=True)


def wrap_untrusted(url: str, text: str) -> str:
    body = text.strip()[:4000]
    return f"---BEGIN UNTRUSTED SOURCE url={url} ---\n{body}\n---END UNTRUSTED SOURCE---"


def _is_retryable(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if status in {408, 409, 429, 500, 502, 503, 504}:
        return True
    name = type(exc).__name__.lower()
    return any(tok in name for tok in ("timeout", "connection", "rate"))


def gateway_status() -> dict[str, Any]:
    return {
        "llm_enabled": settings.llm_enabled,
        "provider": "SpaceXAI" if settings.llm_enabled else "extractive-fallback",
        "aliases": {
            "reasoning-high": settings.alias_model("reasoning-high"),
            "reasoning-fast": settings.alias_model("reasoning-fast"),
            "realtime-voice": settings.alias_model("realtime-voice"),
            "embed-default": settings.alias_model("embed-default"),
        },
        "circuit_open": not _breaker.allow(),
    }
