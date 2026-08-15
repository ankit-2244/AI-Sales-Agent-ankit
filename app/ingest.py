from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.config import DEMO_DIR
from app.crawler import crawl_url, load_local_site
from app.db import connect, dumps, row_to_dict, rows_to_dicts, utcnow
from app.extract import chunk_page, embed, extract_facts


def _site_name(pages: list[dict[str, Any]], fallback: str) -> str:
    home = next((p for p in pages if p["page_type"] == "home"), pages[0] if pages else None)
    if not home:
        return fallback
    title = home["title"].split("–")[0].split("|")[0].split("-")[0].strip()
    return title or fallback


def persist_site(url: str, pages: list[dict[str, Any]], source: str) -> dict[str, Any]:
    if not pages:
        raise ValueError("No usable pages were ingested. Check the URL or try the demo company.")
    name = _site_name(pages, urlparse(url).netloc or "Untitled site")
    with connect() as conn:
        existing = conn.execute("SELECT id FROM sites WHERE url = ?", (url,)).fetchone()
        if existing:
            site_id = int(existing["id"])
            conn.execute("DELETE FROM chunks WHERE site_id = ?", (site_id,))
            conn.execute("DELETE FROM facts WHERE site_id = ?", (site_id,))
            conn.execute("DELETE FROM pages WHERE site_id = ?", (site_id,))
            conn.execute(
                "UPDATE sites SET name = ?, status = 'draft', source = ?, page_count = ?, published_at = NULL WHERE id = ?",
                (name, source, len(pages), site_id),
            )
        else:
            cur = conn.execute(
                "INSERT INTO sites (url, name, status, source, page_count, created_at) VALUES (?, ?, 'draft', ?, ?, ?)",
                (url, name, source, len(pages), utcnow()),
            )
            site_id = int(cur.lastrowid)

        fact_count = 0
        chunk_count = 0
        for page in pages:
            cur = conn.execute(
                "INSERT INTO pages (site_id, url, title, page_type, text) VALUES (?, ?, ?, ?, ?)",
                (site_id, page["url"], page["title"], page["page_type"], page["text"]),
            )
            page_id = int(cur.lastrowid)
            for fact in extract_facts(page["url"], page["page_type"], page["title"], page["text"]):
                if not fact.get("source_url"):
                    continue
                conn.execute(
                    "INSERT INTO facts (site_id, page_id, field, value, source_url, snippet, status) VALUES (?, ?, ?, ?, ?, ?, 'draft')",
                    (site_id, page_id, fact["field"], fact["value"], fact["source_url"], fact["snippet"]),
                )
                fact_count += 1
            for chunk in chunk_page(page["title"], page["text"]):
                conn.execute(
                    """INSERT INTO chunks
                       (site_id, page_id, url, title, heading, page_type, text, embedding, published)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)""",
                    (
                        site_id,
                        page_id,
                        page["url"],
                        page["title"],
                        chunk["heading"],
                        page["page_type"],
                        chunk["text"],
                        dumps(embed(chunk["text"])),
                    ),
                )
                chunk_count += 1

        site = row_to_dict(conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone())
    site["fact_count"] = fact_count
    site["chunk_count"] = chunk_count
    return site


def ingest_web(url: str, max_pages: int | None = None) -> dict[str, Any]:
    pages = crawl_url(url, max_pages=max_pages)
    return persist_site(url, pages, source="web")


def ingest_demo() -> dict[str, Any]:
    folder = Path(DEMO_DIR)
    if not folder.exists():
        raise FileNotFoundError(f"Demo company missing at {folder}")
    pages = load_local_site(folder, "https://northline.example")
    site = persist_site("https://northline.example", pages, source="demo")
    publish_site(int(site["id"]), approve_all=True)
    with connect() as conn:
        fresh = row_to_dict(conn.execute("SELECT * FROM sites WHERE id = ?", (site["id"],)).fetchone())
        fresh["fact_count"] = conn.execute(
            "SELECT COUNT(*) AS n FROM facts WHERE site_id = ?", (site["id"],)
        ).fetchone()["n"]
        fresh["chunk_count"] = conn.execute(
            "SELECT COUNT(*) AS n FROM chunks WHERE site_id = ?", (site["id"],)
        ).fetchone()["n"]
    return fresh


def publish_site(site_id: int, approve_all: bool = False) -> dict[str, Any]:
    with connect() as conn:
        site = conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone()
        if not site:
            raise KeyError(f"Unknown site {site_id}")
        if approve_all:
            conn.execute(
                "UPDATE facts SET status = 'published' WHERE site_id = ? AND status != 'rejected'",
                (site_id,),
            )
        else:
            conn.execute(
                "UPDATE facts SET status = 'published' WHERE site_id = ? AND status = 'approved'",
                (site_id,),
            )
        conn.execute("UPDATE chunks SET published = 1 WHERE site_id = ?", (site_id,))
        conn.execute(
            "UPDATE sites SET status = 'published', published_at = ? WHERE id = ?",
            (utcnow(), site_id),
        )
        return row_to_dict(conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone())


def list_sites() -> list[dict[str, Any]]:
    with connect() as conn:
        sites = rows_to_dicts(conn.execute("SELECT * FROM sites ORDER BY id DESC").fetchall())
        for site in sites:
            site["fact_count"] = conn.execute(
                "SELECT COUNT(*) AS n FROM facts WHERE site_id = ?", (site["id"],)
            ).fetchone()["n"]
            site["approved_facts"] = conn.execute(
                "SELECT COUNT(*) AS n FROM facts WHERE site_id = ? AND status IN ('approved','published')",
                (site["id"],),
            ).fetchone()["n"]
            site["chunk_count"] = conn.execute(
                "SELECT COUNT(*) AS n FROM chunks WHERE site_id = ?", (site["id"],)
            ).fetchone()["n"]
    return sites


def get_site(site_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        site = row_to_dict(conn.execute("SELECT * FROM sites WHERE id = ?", (site_id,)).fetchone())
        if not site:
            return None
        site["pages"] = rows_to_dicts(
            conn.execute("SELECT id, url, title, page_type FROM pages WHERE site_id = ?", (site_id,)).fetchall()
        )
        site["facts"] = rows_to_dicts(
            conn.execute("SELECT * FROM facts WHERE site_id = ? ORDER BY field, id", (site_id,)).fetchall()
        )
        site["pins"] = rows_to_dicts(
            conn.execute("SELECT * FROM pins WHERE site_id = ? ORDER BY id DESC", (site_id,)).fetchall()
        )
        return site


def review_fact(fact_id: int, status: str, value: str | None = None) -> dict[str, Any]:
    if status not in {"draft", "approved", "rejected", "published"}:
        raise ValueError("status must be draft, approved, rejected, or published")
    with connect() as conn:
        row = conn.execute("SELECT * FROM facts WHERE id = ?", (fact_id,)).fetchone()
        if not row:
            raise KeyError(f"Unknown fact {fact_id}")
        if value is not None:
            conn.execute("UPDATE facts SET status = ?, value = ? WHERE id = ?", (status, value, fact_id))
        else:
            conn.execute("UPDATE facts SET status = ? WHERE id = ?", (status, fact_id))
        return row_to_dict(conn.execute("SELECT * FROM facts WHERE id = ?", (fact_id,)).fetchone())
