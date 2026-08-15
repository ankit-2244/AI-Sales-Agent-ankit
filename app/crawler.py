from __future__ import annotations

import io
import re
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.classify import classify_page
from app.config import settings

HEADERS = {"User-Agent": "EntermindSalesRAG/1.0 (+local research crawler)"}
SKIP_EXT = {".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".css", ".js", ".zip", ".mp4", ".woff", ".woff2"}


def _clean(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def html_to_text(html: str, url: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    if not title and soup.find("h1"):
        title = soup.find("h1").get_text(" ", strip=True)
    parts: list[str] = []
    for node in soup.find_all(["h1", "h2", "h3", "p", "li", "td", "th"]):
        line = node.get_text(" ", strip=True)
        if not line:
            continue
        if node.name in {"h1", "h2", "h3"}:
            parts.append(f"\n{line}\n")
        else:
            parts.append(line)
    text = _clean("\n\n".join(parts))
    links: list[str] = []
    pdfs: list[str] = []
    for a in soup.find_all("a", href=True):
        href = urldefrag(urljoin(url, a["href"]))[0]
        if href.lower().endswith(".pdf"):
            pdfs.append(href)
        else:
            links.append(href)
    return {"title": title or url, "text": text, "links": links, "pdfs": pdfs}


def extract_pdf_bytes(data: bytes, url: str) -> dict[str, Any]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    text = _clean("\n".join(pages))
    title = Path(urlparse(url).path).name or url
    return {"title": title, "text": text, "links": [], "pdfs": []}


def same_host(a: str, b: str) -> bool:
    return urlparse(a).netloc.lower().replace("www.", "") == urlparse(b).netloc.lower().replace("www.", "")


def allowed(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False
    suffix = Path(parsed.path).suffix.lower()
    return suffix not in SKIP_EXT


def _link_priority(url: str) -> int:
    path = urlparse(url).path.lower()
    if any(k in path for k in ("pricing", "price", "plans", "plan")):
        return 0
    if any(k in path for k in ("product", "features", "about")):
        return 1
    return 2


def crawl_url(start_url: str, max_pages: int | None = None) -> list[dict[str, Any]]:
    limit = max_pages or settings.max_pages
    seen: set[str] = set()
    queue: deque[str] = deque([start_url])
    pages: list[dict[str, Any]] = []

    with httpx.Client(follow_redirects=True, timeout=20.0, headers=HEADERS) as client:
        while queue and len(pages) < limit:
            url = queue.popleft()
            url = urldefrag(url)[0]
            if url in seen or not allowed(url) or not same_host(start_url, url):
                continue
            seen.add(url)
            try:
                resp = client.get(url)
                resp.raise_for_status()
            except Exception:
                continue
            ctype = resp.headers.get("content-type", "").lower()
            if "pdf" in ctype or url.lower().endswith(".pdf"):
                parsed = extract_pdf_bytes(resp.content, url)
            elif "html" in ctype or url.lower().endswith((".html", ".htm")) or not Path(urlparse(url).path).suffix:
                parsed = html_to_text(resp.text, str(resp.url))
            else:
                continue
            if len(parsed["text"]) < 40:
                continue
            page_type = classify_page(str(resp.url), parsed["title"], parsed["text"])
            pages.append(
                {
                    "url": str(resp.url),
                    "title": parsed["title"],
                    "text": parsed["text"],
                    "page_type": page_type,
                }
            )
            new_links = [link for link in parsed["links"] + parsed["pdfs"] if link not in seen and same_host(start_url, link)]
            for link in sorted(new_links, key=_link_priority):
                if _link_priority(link) == 0:
                    queue.appendleft(link)
                else:
                    queue.append(link)
    return pages


def load_local_site(folder: Path, public_base: str) -> list[dict[str, Any]]:
    pages: list[dict[str, Any]] = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(folder).as_posix()
        url = f"{public_base.rstrip('/')}/{rel}"
        if path.suffix.lower() == ".pdf":
            parsed = extract_pdf_bytes(path.read_bytes(), url)
        elif path.suffix.lower() in {".html", ".htm", ".txt", ".md"}:
            parsed = html_to_text(path.read_text(encoding="utf-8"), url)
        else:
            continue
        if len(parsed["text"]) < 40:
            continue
        page_type = classify_page(url, parsed["title"], parsed["text"])
        pages.append(
            {
                "url": url,
                "title": parsed["title"],
                "text": parsed["text"],
                "page_type": page_type,
            }
        )
    return pages
