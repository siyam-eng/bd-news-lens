"""Tier 1 RSS/Atom feed parser."""

from __future__ import annotations

from datetime import datetime

import feedparser

from bdnews.config import SourceConfig
from bdnews.ingest.normalize import (
    article_id_for_url,
    canonicalize_url,
    normalize_text,
    parse_published_at,
    truncate_snippet,
)
from bdnews.models import NormalizedArticle


def _extract_entry_summary(entry: object) -> str:
    getter = getattr(entry, "get", None)
    if getter is None:
        return ""

    summary = getter("summary") or getter("description") or ""
    if not summary:
        content_list = getter("content")
        if isinstance(content_list, list) and content_list:
            first = content_list[0]
            if isinstance(first, dict):
                summary = first.get("value", "")
    return truncate_snippet(str(summary), max_chars=400)


def _extract_entry_published(entry: object, fallback_utc: datetime) -> datetime:
    getter = getattr(entry, "get", None)
    if getter is None:
        return fallback_utc

    for key in ("published", "updated", "pubDate", "created"):
        raw = getter(key)
        if raw:
            return parse_published_at(str(raw), fallback_utc)

    for parsed_key in ("published_parsed", "updated_parsed"):
        struct_time = getter(parsed_key)
        if struct_time is not None:
            try:
                dt = datetime(*struct_time[:6], tzinfo=fallback_utc.tzinfo)
                return dt
            except (TypeError, ValueError):
                continue

    return fallback_utc


def _extract_entry_section(entry: object) -> str | None:
    getter = getattr(entry, "get", None)
    if getter is None:
        return None
    tags = getter("tags")
    if isinstance(tags, list) and tags:
        first = tags[0]
        if isinstance(first, dict):
            term = normalize_text(str(first.get("term", "")))
            if term:
                return term
    return None


def parse_feed_bytes(
    content: bytes,
    source: SourceConfig,
    fetched_at: datetime,
) -> list[NormalizedArticle]:
    """Parse RSS/Atom XML bytes into deduplicated NormalizedArticle objects."""
    if not content or not content.strip():
        raise ValueError("Empty feed response")

    parsed = feedparser.parse(content)
    entries = getattr(parsed, "entries", [])
    bozo = bool(getattr(parsed, "bozo", False))
    if bozo and not entries:
        exc = getattr(parsed, "bozo_exception", None)
        raise ValueError(f"Malformed XML feed: {exc}")

    base_url = source.homepage_url or (source.rss_urls[0] if source.rss_urls else None)
    articles: list[NormalizedArticle] = []
    seen_ids: set[str] = set()

    for entry in entries:
        raw_link = entry.get("link")
        if not raw_link:
            continue
        try:
            canon_url = canonicalize_url(str(raw_link), base_url=base_url)
        except ValueError:
            continue

        title = normalize_text(str(entry.get("title", "")))
        if not title:
            continue

        aid = article_id_for_url(canon_url)
        if aid in seen_ids:
            continue
        seen_ids.add(aid)

        snippet = _extract_entry_summary(entry)
        published_at = _extract_entry_published(entry, fetched_at)
        section = _extract_entry_section(entry)

        articles.append(
            NormalizedArticle(
                id=aid,
                source_id=source.id,
                org_group=source.org_group,
                language=source.language,
                url=canon_url,
                title=title,
                snippet=snippet,
                section=section,
                homepage_rank=None,
                published_at=published_at,
                fetched_at=fetched_at,
                last_seen_at=fetched_at,
            )
        )

    return articles
