from __future__ import annotations

import re
from urllib.parse import urlparse

PAGE_TYPES = (
    "pricing",
    "product",
    "about",
    "contact",
    "legal",
    "docs",
    "blog",
    "home",
    "other",
)

_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("pricing", ("pricing", "price", "plans", "plan", "cost", "quote")),
    ("product", ("product", "products", "feature", "features", "solution", "catalog", "services")),
    ("about", ("about", "company", "team", "story", "mission")),
    ("contact", ("contact", "support", "help", "talk")),
    ("legal", ("legal", "privacy", "terms", "warranty", "policy", "policies", "compliance")),
    ("docs", ("docs", "documentation", "guide", "manual", "faq")),
    ("blog", ("blog", "news", "article", "insights")),
]


def classify_page(url: str, title: str, text: str) -> str:
    path = _path(url).strip("/")
    fname = path.split("/")[-1]
    fname = re.sub(r"\.(html?|pdf)$", "", fname)
    if fname in {"", "index", "home"}:
        return "home"
    for page_type, keys in _RULES:
        if fname == page_type or any(fname == k or fname.startswith(f"{k}-") or fname.startswith(f"{k}_") for k in keys):
            return page_type
    title_l = (title or "").lower()
    for page_type, keys in _RULES:
        if any(re.search(rf"\b{re.escape(k)}\b", title_l) for k in keys):
            return page_type
    blob = (text or "")[:800].lower()
    for page_type, keys in _RULES:
        if any(re.search(rf"\b{re.escape(k)}\b", blob) for k in keys):
            return page_type
    return "other"


def _path(url: str) -> str:
    parsed = urlparse(url)
    return (parsed.path or "").lower()
