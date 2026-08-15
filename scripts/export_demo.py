"""Write frontend/data/northline.json from the demo company pages."""

from __future__ import annotations

import json
from pathlib import Path

from app.config import DEMO_DIR, ROOT
from app.crawler import load_local_site
from app.extract import chunk_page, extract_facts


def main() -> None:
    pages = load_local_site(Path(DEMO_DIR), "https://northline.example")
    chunks = []
    facts = []
    for i, page in enumerate(pages, start=1):
        page["id"] = i
        for fact in extract_facts(page["url"], page["page_type"], page["title"], page["text"]):
            facts.append(
                {
                    "id": len(facts) + 1,
                    "field": fact["field"],
                    "value": fact["value"],
                    "source_url": fact["source_url"],
                    "snippet": fact["snippet"],
                    "status": "published",
                }
            )
        for chunk in chunk_page(page["title"], page["text"]):
            chunks.append(
                {
                    "id": len(chunks) + 1,
                    "url": page["url"],
                    "title": page["title"],
                    "heading": chunk["heading"],
                    "page_type": page["page_type"],
                    "text": chunk["text"],
                }
            )

    site = {
        "id": "northline",
        "name": "Northline Climate",
        "url": "https://northline.example",
        "status": "published",
        "source": "demo",
        "pages": [{"id": p["id"], "url": p["url"], "title": p["title"], "page_type": p["page_type"], "text": p["text"]} for p in pages],
        "chunks": chunks,
        "facts": facts,
        "pins": [],
    }
    out = ROOT / "frontend" / "data" / "northline.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(site, indent=2), encoding="utf-8")
    print(f"wrote {out} pages={len(pages)} chunks={len(chunks)} facts={len(facts)}")


if __name__ == "__main__":
    main()
