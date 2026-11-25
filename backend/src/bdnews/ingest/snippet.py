"""Tier 3 on-demand article lead snippet extractor (<= 400 chars)."""

from __future__ import annotations

import trafilatura
from bs4 import BeautifulSoup

from bdnews.ingest.normalize import truncate_snippet


def extract_lead_snippet(html: str, max_chars: int = 400) -> str:
    """Extract a concise lead snippet using trafilatura with meta/paragraph fallback."""
    if not html or not html.strip():
        return ""

    extracted = trafilatura.extract(
        html,
        include_comments=False,
        include_tables=False,
        favor_precision=True,
    )
    if extracted and len(extracted.strip()) >= 20:
        return truncate_snippet(extracted, max_chars=max_chars)

    soup = BeautifulSoup(html, "lxml")
    for attr, key in (("property", "og:description"), ("name", "description")):
        meta = soup.find("meta", attrs={attr: key})
        if meta and meta.get("content"):
            candidate = truncate_snippet(str(meta["content"]), max_chars=max_chars)
            if candidate:
                return candidate

    paragraphs = [p.get_text(" ", strip=True) for p in soup.select("article p, main p, p")]
    joined = " ".join(text for text in paragraphs[:3] if len(text) >= 20)
    return truncate_snippet(joined, max_chars=max_chars)
