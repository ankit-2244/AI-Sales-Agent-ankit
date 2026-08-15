from __future__ import annotations

import httpx

from app.config import settings
from app.gateway import GatewayError


def transcribe_audio(data: bytes, filename: str = "clip.webm", mime: str = "audio/webm") -> str:
    if not settings.llm_enabled:
        raise GatewayError("No XAI_API_KEY — browser speech still works in Chrome/Safari", "STT_DISABLED")
    if not data:
        raise GatewayError("Empty audio", "EMPTY_AUDIO")

    files = {"file": (filename, data, mime or "application/octet-stream")}
    with httpx.Client(timeout=60.0) as client:
        resp = client.post(
            "https://api.x.ai/v1/stt",
            headers={"Authorization": f"Bearer {settings.xai_api_key}"},
            files=files,
            data={"model": "grok-stt"},
        )
    if resp.status_code >= 400:
        raise GatewayError(resp.text[:300] or "STT request failed", "STT_FAILED", retryable=resp.status_code >= 500)
    payload = resp.json()
    text = (payload.get("text") or "").strip()
    if not text:
        raise GatewayError("Empty transcript", "EMPTY")
    return text
