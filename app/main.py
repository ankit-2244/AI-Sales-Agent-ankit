from __future__ import annotations

from pathlib import Path
from typing import Any

import uvicorn
import base64

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent import _llm_answer, run_turn
from app.config import FRONTEND_DIR, STATIC_DIR, settings
from app.crawler import crawl_url
from app.db import connect, init_db, row_to_dict, rows_to_dicts, utcnow
from app.gateway import GatewayError, gateway_status
from app.guardrails import check_answer
from app.ingest import get_site, ingest_demo, ingest_web, list_sites, publish_site, review_fact
from app.stt import transcribe_audio

app = FastAPI(title="Entermind Sales Agent RAG", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class IngestBody(BaseModel):
    url: str
    max_pages: int | None = Field(default=None, ge=1, le=80)


class ReviewBody(BaseModel):
    status: str
    value: str | None = None


class PinBody(BaseModel):
    question: str
    answer: str
    source_url: str


class ChatBody(BaseModel):
    question: str
    site_id: int | None = None
    company: str | None = None
    chunks: list[dict[str, Any]] | None = None


class LeadBody(BaseModel):
    site_id: int
    name: str
    email: str
    notes: str = ""
    score: int = 0


class SttBody(BaseModel):
    audio: str
    mime: str = "audio/webm"


@app.on_event("startup")
def startup() -> None:
    init_db()
    STATIC_DIR.mkdir(parents=True, exist_ok=True)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "host": "local", "gateway": gateway_status()}


@app.get("/api/sites")
def api_sites() -> list[dict[str, Any]]:
    return list_sites()


@app.get("/api/sites/{site_id}")
def api_site(site_id: int) -> dict[str, Any]:
    site = get_site(site_id)
    if not site:
        raise HTTPException(404, "Site not found")
    return site


@app.post("/api/sites/demo")
def api_demo() -> dict[str, Any]:
    return ingest_demo()


@app.post("/api/ingest")
def api_ingest_pages(body: IngestBody) -> dict[str, Any]:
    url = body.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(400, "url must start with http:// or https://")
    pages = crawl_url(url, max_pages=body.max_pages)
    if not pages:
        raise HTTPException(422, "No usable pages. The site may block crawlers or need JavaScript.")
    home = next((p for p in pages if p["page_type"] == "home"), pages[0])
    name = (home["title"] or url).split("–")[0].split("|")[0].split("-")[0].strip()
    return {"name": name or url, "url": url, "source": "web", "pages": pages}


@app.post("/api/sites/ingest")
def api_ingest(body: IngestBody) -> dict[str, Any]:
    url = body.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(400, "url must start with http:// or https://")
    try:
        return ingest_web(url, max_pages=body.max_pages)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/sites/{site_id}/publish")
def api_publish(site_id: int, approve_all: bool = False) -> dict[str, Any]:
    try:
        return publish_site(site_id, approve_all=approve_all)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/api/facts/{fact_id}/review")
def api_review(fact_id: int, body: ReviewBody) -> dict[str, Any]:
    try:
        return review_fact(fact_id, body.status, body.value)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/sites/{site_id}/pins")
def api_add_pin(site_id: int, body: PinBody) -> dict[str, Any]:
    with connect() as conn:
        if not conn.execute("SELECT id FROM sites WHERE id = ?", (site_id,)).fetchone():
            raise HTTPException(404, "Site not found")
        cur = conn.execute(
            "INSERT INTO pins (site_id, question, answer, source_url, active) VALUES (?, ?, ?, ?, 1)",
            (site_id, body.question.strip(), body.answer.strip(), body.source_url.strip()),
        )
        return row_to_dict(conn.execute("SELECT * FROM pins WHERE id = ?", (cur.lastrowid,)).fetchone())


@app.delete("/api/pins/{pin_id}")
def api_del_pin(pin_id: int) -> dict[str, Any]:
    with connect() as conn:
        conn.execute("UPDATE pins SET active = 0 WHERE id = ?", (pin_id,))
    return {"ok": True}


@app.post("/api/chat")
def api_chat(body: ChatBody) -> dict[str, Any]:
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "question is required")
    if body.chunks:
        if not settings.llm_enabled:
            raise HTTPException(409, "No XAI_API_KEY. Extractive answers still work in the browser.")
        try:
            answer = _llm_answer(question, body.chunks, body.company or "the company")
        except GatewayError as exc:
            raise HTTPException(502, str(exc)) from exc
        hits = check_answer(answer, body.chunks)
        if hits:
            raise HTTPException(422, "Model answer failed grounding guards")
        return {"answer": answer, "provider": "SpaceXAI"}
    if body.site_id is None:
        raise HTTPException(400, "site_id or chunks is required")
    try:
        return run_turn(body.site_id, question)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/sites/{site_id}/traces")
def api_traces(site_id: int) -> list[dict[str, Any]]:
    with connect() as conn:
        return rows_to_dicts(
            conn.execute(
                "SELECT * FROM traces WHERE site_id = ? ORDER BY id DESC LIMIT 50",
                (site_id,),
            ).fetchall()
        )


@app.post("/api/leads")
def api_lead(body: LeadBody) -> dict[str, Any]:
    with connect() as conn:
        if not conn.execute("SELECT id FROM sites WHERE id = ?", (body.site_id,)).fetchone():
            raise HTTPException(404, "Site not found")
        cur = conn.execute(
            "INSERT INTO leads (site_id, name, email, notes, score, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (body.site_id, body.name.strip(), body.email.strip(), body.notes.strip(), body.score, utcnow()),
        )
        return row_to_dict(conn.execute("SELECT * FROM leads WHERE id = ?", (cur.lastrowid,)).fetchone())


@app.post("/api/stt")
async def api_stt(request: Request) -> dict[str, Any]:
    ctype = (request.headers.get("content-type") or "").lower()
    try:
        if "application/json" in ctype:
            body = SttBody.model_validate(await request.json())
            raw = body.audio
            if "," in raw[:80]:
                raw = raw.split(",", 1)[1]
            data = base64.b64decode(raw)
            mime = body.mime or "audio/webm"
            name = "clip.webm"
        else:
            form = await request.form()
            upload = form.get("file")
            if upload is None:
                raise HTTPException(400, "file or audio is required")
            data = await upload.read()
            mime = getattr(upload, "content_type", None) or "audio/webm"
            name = getattr(upload, "filename", None) or "clip.webm"
        text = transcribe_audio(data, filename=name, mime=mime)
    except GatewayError as exc:
        code = 409 if exc.code == "STT_DISABLED" else 502
        raise HTTPException(code, str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Could not read audio: {exc}") from exc
    return {"text": text, "provider": "SpaceXAI"}


@app.get("/api/sites/{site_id}/leads")
def api_leads(site_id: int) -> list[dict[str, Any]]:
    with connect() as conn:
        return rows_to_dicts(
            conn.execute("SELECT * FROM leads WHERE site_id = ? ORDER BY id DESC", (site_id,)).fetchall()
        )


@app.get("/")
def index() -> FileResponse:
    target = FRONTEND_DIR / "index.html"
    if not target.exists():
        target = STATIC_DIR / "index.html"
    return FileResponse(target)


@app.get("/styles.css")
@app.get("/app.js")
@app.get("/rag.js")
def frontend_asset(request: Request) -> FileResponse:
    name = request.url.path.lstrip("/")
    path = FRONTEND_DIR / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


@app.get("/data/{name}")
def frontend_data(name: str) -> FileResponse:
    path = FRONTEND_DIR / "data" / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


if (STATIC_DIR / "index.html").exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def run() -> None:
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
