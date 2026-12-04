"""Async editorial fetcher for RSS/Atom feeds, HTML opinion sections, and single URLs."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

import feedparser
import httpx
from bs4 import BeautifulSoup

from bdnews.editorials.config import (
    EditorialsConfig,
    EditorialScope,
    EditorialSourceConfig,
)
from bdnews.editorials.extractor import (
    extract_editorial_document,
    normalize_paragraph,
    strip_markdown_paragraphs,
)
from bdnews.editorials.models import (
    EditorialSourceRunRecord,
    ExtractedEditorial,
    ImportUrlPreviewResponse,
)
from bdnews.editorials.storage import EditorialStore
from bdnews.editorials.tagger import tag_editorial
from bdnews.ingest.homepage import _same_site
from bdnews.ingest.normalize import (
    article_id_for_url,
    canonicalize_url,
    parse_published_at,
)
from bdnews.models import SourceStatus

DEFAULT_EDITORIAL_HEADERS = {
    "User-Agent": "BDNewsLens/1.0 (+local-editorial-reader)",
    "Accept-Language": "en-US,en;q=0.9,bn;q=0.8",
}


class UpstreamFetchError(RuntimeError):
    """Raised when fetching a single editorial URL fails at the network or HTTP layer."""


class EmptyExtractionError(ValueError):
    """Raised when an HTML page yields no usable editorial paragraphs."""


@dataclass
class _CandidateItem:
    url: str
    title: str = ""
    author: str | None = None
    published_at: datetime | None = None
    rss_html: str = ""


class _DomainLimiter:
    """Global and per-domain concurrency limiters with polite per-host spacing."""

    def __init__(self, max_global: int = 5, polite_delay_s: float = 0.4) -> None:
        self._global = asyncio.Semaphore(max_global)
        self._domains: dict[str, asyncio.Semaphore] = defaultdict(lambda: asyncio.Semaphore(1))
        self._polite_delay_s = polite_delay_s

    async def get(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        host = (urlsplit(url).hostname or "default").lower()
        domain_sem = self._domains[host]
        async with self._global, domain_sem:
            try:
                return await client.get(url, headers=headers)
            finally:
                if self._polite_delay_s > 0:
                    await asyncio.sleep(self._polite_delay_s)


def _is_blocked(status_code: int, body: str) -> bool:
    if status_code in {403, 429}:
        return True
    lowered = body[:2000].lower()
    return status_code >= 400 and (
        "cloudflare" in lowered
        or "cf-browser-verification" in lowered
        or "just a moment" in lowered
    )


def _classify_http_status(status_code: int, body: str) -> SourceStatus:
    return "blocked" if _is_blocked(status_code, body) else "parse_error"


def _extract_entry_rss_html(entry: object) -> str:
    getter = getattr(entry, "get", None)
    if getter is None:
        return ""
    content_list = getter("content")
    if isinstance(content_list, list) and content_list:
        parts: list[str] = []
        for item in content_list:
            if isinstance(item, dict) and item.get("value"):
                parts.append(str(item["value"]))
        if parts:
            return "\n".join(parts)
    for key in ("summary", "description"):
        val = getter(key)
        if val:
            return str(val)
    return ""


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
                return datetime(*struct_time[:6], tzinfo=UTC)
            except (TypeError, ValueError):
                continue
    return fallback_utc


def _parse_rss_candidates(
    content: bytes,
    source: EditorialSourceConfig,
    max_items: int,
    now_utc: datetime,
) -> list[_CandidateItem]:
    if not content or not content.strip():
        raise ValueError("Empty feed response")

    parsed = feedparser.parse(content)
    entries = getattr(parsed, "entries", [])
    bozo = bool(getattr(parsed, "bozo", False))
    if bozo and not entries:
        exc = getattr(parsed, "bozo_exception", None)
        raise ValueError(f"Malformed XML feed: {exc}")

    candidates: list[_CandidateItem] = []
    seen_urls: set[str] = set()
    for entry in entries:
        raw_link = entry.get("link")
        if not raw_link:
            continue
        try:
            canon_url = canonicalize_url(str(raw_link), base_url=source.rss_url)
        except ValueError:
            continue
        if canon_url in seen_urls:
            continue
        seen_urls.add(canon_url)

        title = normalize_paragraph(str(entry.get("title", "")))
        author = normalize_paragraph(str(entry.get("author", "") or "")) or None
        published_at = _extract_entry_published(entry, now_utc)
        rss_html = _extract_entry_rss_html(entry)

        candidates.append(
            _CandidateItem(
                url=canon_url,
                title=title,
                author=author,
                published_at=published_at,
                rss_html=rss_html,
            )
        )
        if len(candidates) >= max_items:
            break
    return candidates


def _parse_html_candidates(
    html: str,
    source: EditorialSourceConfig,
    max_items: int,
) -> list[_CandidateItem]:
    if not html.strip() or not source.section_url or not source.link_selector:
        return []

    soup = BeautifulSoup(html, "lxml")
    section_canon = canonicalize_url(source.section_url).rstrip("/")

    candidates: list[_CandidateItem] = []
    seen_urls: set[str] = set()
    for tag in soup.select(source.link_selector):
        href = tag.get("href")
        if not href:
            continue
        raw_href = str(href).strip()
        if not raw_href or raw_href.startswith("#"):
            continue
        try:
            canon_url = canonicalize_url(raw_href, base_url=source.section_url)
        except ValueError:
            continue
        if not _same_site(canon_url, source.section_url):
            continue
        if canon_url.rstrip("/") == section_canon:
            continue
        if source.url_include_pattern and source.url_include_pattern not in canon_url:
            continue
        if canon_url in seen_urls:
            continue
        seen_urls.add(canon_url)

        title = normalize_paragraph(
            tag.get_text(" ", strip=True)
            or str(tag.get("title") or "")
            or str(tag.get("aria-label") or "")
        )
        candidates.append(_CandidateItem(url=canon_url, title=title))
        if len(candidates) >= max_items:
            break
    return candidates


async def _extract_candidate(
    candidate: _CandidateItem,
    source: EditorialSourceConfig,
    cfg: EditorialsConfig,
    client: httpx.AsyncClient,
    limiter: _DomainLimiter,
    now_utc: datetime,
) -> tuple[ExtractedEditorial | None, str | None]:
    """Extract an editorial from RSS HTML or fetched page HTML."""
    doc: ExtractedEditorial | None = None
    fetch_err: str | None = None
    min_words = cfg.settings.min_word_count

    if source.prefer_rss_content and candidate.rss_html.strip():
        wrapped = f"<html><body>{candidate.rss_html}</body></html>"
        rss_doc = await asyncio.to_thread(
            extract_editorial_document,
            wrapped,
            fallback_title=candidate.title,
            fallback_author=candidate.author,
            url=candidate.url,
            now_utc=candidate.published_at or now_utc,
        )
        if rss_doc.word_count >= min_words:
            doc = rss_doc

    if doc is None:
        try:
            resp = await limiter.get(client, candidate.url)
            if resp.status_code >= 400:
                fetch_err = f"HTTP {resp.status_code} ({candidate.url})"
            else:
                page_doc = await asyncio.to_thread(
                    extract_editorial_document,
                    resp.text,
                    fallback_title=candidate.title,
                    fallback_author=candidate.author,
                    url=candidate.url,
                    now_utc=candidate.published_at or now_utc,
                )
                if page_doc.word_count >= min_words or not candidate.rss_html.strip():
                    doc = page_doc
        except httpx.HTTPError as exc:
            fetch_err = f"Fetch error ({candidate.url}): {exc}"

    if (doc is None or doc.word_count < min_words) and candidate.rss_html.strip():
        wrapped = f"<html><body>{candidate.rss_html}</body></html>"
        rss_doc = await asyncio.to_thread(
            extract_editorial_document,
            wrapped,
            fallback_title=candidate.title,
            fallback_author=candidate.author,
            url=candidate.url,
            now_utc=candidate.published_at or now_utc,
        )
        if doc is None or rss_doc.word_count > doc.word_count:
            doc = rss_doc

    return (doc, fetch_err)


async def fetch_editorial_source(
    source: EditorialSourceConfig,
    cfg: EditorialsConfig,
    store: EditorialStore | None,
    run_id: str,
    client: httpx.AsyncClient,
    limiter: _DomainLimiter,
    known_urls: set[str],
    now_utc: datetime,
    *,
    persist: bool = True,
) -> EditorialSourceRunRecord:
    """Fetch and extract new editorials for a single configured source."""
    if not source.enabled:
        record = EditorialSourceRunRecord(
            run_id=run_id,
            source_id=source.id,
            status="disabled",
            articles_found=0,
            new_articles=0,
            latency_ms=0,
            checked_at=now_utc,
        )
        if persist and store is not None:
            store.record_editorial_run(record)
        return record

    t0 = time.monotonic()
    errors: list[str] = []
    candidates: list[_CandidateItem] = []
    feed_status: SourceStatus = "ok"

    target_url = source.rss_url if source.kind == "rss" else source.section_url
    if not target_url:
        feed_status = "parse_error"
        errors.append("Missing source URL")
    else:
        try:
            resp = await limiter.get(client, target_url)
            if resp.status_code >= 400:
                feed_status = _classify_http_status(resp.status_code, resp.text)
                errors.append(f"Source HTTP {resp.status_code} ({target_url})")
            elif source.kind == "rss":
                candidates = _parse_rss_candidates(
                    resp.content,
                    source,
                    cfg.settings.max_articles_per_source,
                    now_utc,
                )
            else:
                candidates = _parse_html_candidates(
                    resp.text,
                    source,
                    cfg.settings.max_articles_per_source,
                )
                if not candidates:
                    feed_status = "parse_error"
                    errors.append("Section page yielded zero matching editorial links")
        except httpx.TimeoutException as exc:
            feed_status = "timeout"
            errors.append(f"Timeout ({target_url}): {exc}")
        except httpx.HTTPError as exc:
            feed_status = "parse_error"
            errors.append(f"HTTP error ({target_url}): {exc}")
        except ValueError as exc:
            feed_status = "parse_error"
            errors.append(f"Parse error ({target_url}): {exc}")

    new_count = 0
    article_fetch_errors = 0
    unseen_candidates = [c for c in candidates if c.url not in known_urls]

    for cand in unseen_candidates:
        doc, fetch_err = await _extract_candidate(cand, source, cfg, client, limiter, now_utc)
        if fetch_err:
            article_fetch_errors += 1
            errors.append(fetch_err)
        if doc is None or not doc.paragraphs or doc.word_count < cfg.settings.min_word_count:
            continue

        known_urls.add(cand.url)
        published = cand.published_at or doc.published_at
        themes = tag_editorial(
            doc.title, strip_markdown_paragraphs(doc.paragraphs), cfg.themes
        )

        if persist and store is not None:
            _, inserted = store.insert_scraped_article(
                article_id=article_id_for_url(cand.url),
                source_id=source.id,
                source_name=source.name,
                scope=source.scope,
                language=doc.language,
                url=cand.url,
                title=doc.title or cand.title or cand.url,
                author=doc.author or cand.author,
                published_at=published,
                fetched_at=now_utc,
                word_count=doc.word_count,
                reading_time_min=doc.reading_time_min,
                summary=doc.summary,
                paragraphs=doc.paragraphs,
                themes=themes,
                is_manual=False,
            )
            if inserted:
                new_count += 1
        else:
            new_count += 1

    final_status: SourceStatus = feed_status
    if feed_status == "ok" and article_fetch_errors > 0 and new_count == 0 and unseen_candidates:
        final_status = "partial"

    latency_ms = int((time.monotonic() - t0) * 1000)
    record = EditorialSourceRunRecord(
        run_id=run_id,
        source_id=source.id,
        status=final_status,
        articles_found=len(candidates),
        new_articles=new_count,
        latency_ms=latency_ms,
        error_message="; ".join(errors[:5]) if errors else None,
        checked_at=now_utc,
    )
    if persist and store is not None:
        store.record_editorial_run(record)
    return record


async def fetch_all_editorial_sources(
    cfg: EditorialsConfig,
    store: EditorialStore | None,
    *,
    run_id: str | None = None,
    client: httpx.AsyncClient | None = None,
    polite_delay_s: float | None = None,
    persist: bool = True,
    now_utc: datetime | None = None,
) -> list[EditorialSourceRunRecord]:
    """Fetch all configured editorial sources concurrently with per-source fault isolation."""
    timestamp = now_utc or datetime.now(UTC)
    effective_run_id = run_id or f"edrun_{timestamp.strftime('%Y%m%dT%H%M%SZ')}"
    delay = cfg.settings.polite_delay_seconds if polite_delay_s is None else polite_delay_s
    limiter = _DomainLimiter(max_global=5, polite_delay_s=delay)
    known_urls = store.existing_urls() if store is not None else set()

    owns_client = client is None
    if owns_client:
        timeout = httpx.Timeout(
            connect=5.0,
            read=cfg.settings.timeout_seconds,
            write=5.0,
            pool=5.0,
        )
        http_client = httpx.AsyncClient(
            headers=DEFAULT_EDITORIAL_HEADERS,
            timeout=timeout,
            follow_redirects=True,
            max_redirects=5,
        )
    else:
        http_client = client

    try:
        tasks = [
            fetch_editorial_source(
                source=source,
                cfg=cfg,
                store=store,
                run_id=effective_run_id,
                client=http_client,
                limiter=limiter,
                known_urls=known_urls,
                now_utc=timestamp,
                persist=persist,
            )
            for source in cfg.sources
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        if owns_client:
            await http_client.aclose()

    records: list[EditorialSourceRunRecord] = []
    for source, result in zip(cfg.sources, results, strict=True):
        if isinstance(result, Exception):
            rec = EditorialSourceRunRecord(
                run_id=effective_run_id,
                source_id=source.id,
                status="parse_error",
                articles_found=0,
                new_articles=0,
                latency_ms=0,
                error_message=str(result),
                checked_at=timestamp,
            )
            if persist and store is not None:
                store.record_editorial_run(rec)
            records.append(rec)
        else:
            records.append(result)
    return records


def _infer_scope_for_url(canon_url: str, cfg: EditorialsConfig) -> EditorialScope:
    host = (urlsplit(canon_url).hostname or "").lower()
    if host.endswith(".bd"):
        return "bangladesh"
    for src in cfg.sources:
        if src.scope != "bangladesh":
            continue
        src_url = src.rss_url or src.section_url or ""
        if src_url and _same_site(canon_url, src_url):
            return "bangladesh"
    return "international"


def _infer_source_name(canon_url: str, sitename: str | None) -> str:
    if sitename:
        return sitename
    host = (urlsplit(canon_url).hostname or "Web Import").lower()
    return host.removeprefix("www.")


async def fetch_and_extract_url(
    url: str,
    cfg: EditorialsConfig,
    *,
    client: httpx.AsyncClient | None = None,
    scope: EditorialScope | None = None,
    source_name: str | None = None,
    themes: list[str] | None = None,
    now_utc: datetime | None = None,
) -> ImportUrlPreviewResponse:
    """Validate, fetch, and extract an arbitrary editorial URL for preview or import."""
    canon_url = canonicalize_url(url)
    timestamp = now_utc or datetime.now(UTC)

    owns_client = client is None
    if owns_client:
        timeout = httpx.Timeout(
            connect=5.0,
            read=cfg.settings.timeout_seconds,
            write=5.0,
            pool=5.0,
        )
        http_client = httpx.AsyncClient(
            headers=DEFAULT_EDITORIAL_HEADERS,
            timeout=timeout,
            follow_redirects=True,
            max_redirects=5,
        )
    else:
        http_client = client

    try:
        try:
            resp = await http_client.get(canon_url)
        except httpx.HTTPError as exc:
            raise UpstreamFetchError(f"Failed to fetch {canon_url}: {exc}") from exc

        if resp.status_code >= 400:
            raise UpstreamFetchError(f"Upstream returned HTTP {resp.status_code} for {canon_url}")
        html_text = resp.text
    finally:
        if owns_client:
            await http_client.aclose()

    doc = await asyncio.to_thread(
        extract_editorial_document,
        html_text,
        url=canon_url,
        now_utc=timestamp,
    )
    if not doc.paragraphs or doc.word_count == 0:
        raise EmptyExtractionError(f"No readable editorial paragraphs found at {canon_url}")

    resolved_scope = scope or _infer_scope_for_url(canon_url, cfg)
    resolved_source_name = (
        normalize_paragraph(source_name)
        if source_name
        else _infer_source_name(canon_url, doc.sitename)
    )
    resolved_themes = (
        list(themes)
        if themes is not None
        else tag_editorial(doc.title, strip_markdown_paragraphs(doc.paragraphs), cfg.themes)
    )

    return ImportUrlPreviewResponse(
        title=doc.title or resolved_source_name,
        source_name=resolved_source_name,
        scope=resolved_scope,
        language=doc.language,
        url=canon_url,
        author=doc.author,
        published_at=doc.published_at,
        word_count=doc.word_count,
        reading_time_min=doc.reading_time_min,
        summary=doc.summary,
        paragraphs=doc.paragraphs,
        themes=resolved_themes,
    )
