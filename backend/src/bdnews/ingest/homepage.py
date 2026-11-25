"""Tier 2 declarative CSS homepage lead extractor."""

from __future__ import annotations

from datetime import datetime
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from bdnews.config import SourceConfig
from bdnews.ingest.normalize import (
    article_id_for_url,
    canonicalize_url,
    normalize_text,
)
from bdnews.models import NormalizedArticle

_BD_SECOND_LEVEL = {"com.bd", "net.bd", "org.bd", "gov.bd", "edu.bd"}


def _registrable_domain(host: str) -> str:
    parts = host.lower().split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in _BD_SECOND_LEVEL:
        return ".".join(parts[-3:])
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return host.lower()


def _same_site(candidate_url: str, homepage_url: str) -> bool:
    cand_host = urlsplit(candidate_url).hostname or ""
    home_host = urlsplit(homepage_url).hostname or ""
    if not cand_host or not home_host:
        return False
    return _registrable_domain(cand_host) == _registrable_domain(home_host)


def extract_homepage_leads(
    html: str,
    source: SourceConfig,
    fetched_at: datetime,
) -> list[NormalizedArticle]:
    """Extract top front-page headline links and assign homepage_rank (1..max_leads)."""
    if not html.strip() or not source.homepage_url:
        return []

    soup = BeautifulSoup(html, "lxml")
    selector = source.homepage_selectors.headline_links
    max_leads = source.homepage_selectors.max_leads

    leads: list[NormalizedArticle] = []
    seen_ids: set[str] = set()

    for tag in soup.select(selector):
        href = tag.get("href")
        if not href:
            continue
        raw_href = str(href).strip()
        if not raw_href or raw_href.startswith("#"):
            continue

        try:
            canon_url = canonicalize_url(raw_href, base_url=source.homepage_url)
        except ValueError:
            continue

        if not _same_site(canon_url, source.homepage_url):
            continue

        # Skip pure homepage self-links.
        if urlsplit(canon_url).path in {"", "/"} and not urlsplit(canon_url).query:
            continue

        raw_title = (
            tag.get_text(" ", strip=True)
            or str(tag.get("title") or "")
            or str(tag.get("aria-label") or "")
        )
        title = normalize_text(raw_title)
        if len(title) < 12:
            continue

        aid = article_id_for_url(canon_url)
        if aid in seen_ids:
            continue
        seen_ids.add(aid)

        leads.append(
            NormalizedArticle(
                id=aid,
                source_id=source.id,
                org_group=source.org_group,
                language=source.language,
                url=canon_url,
                title=title,
                snippet="",
                section=None,
                homepage_rank=len(leads) + 1,
                published_at=fetched_at,
                fetched_at=fetched_at,
                last_seen_at=fetched_at,
            )
        )
        if len(leads) >= max_leads:
            break

    return leads
