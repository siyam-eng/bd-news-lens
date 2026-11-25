"""Async 3-tier news fetcher with concurrency controls and per-source fault isolation."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from bdnews.config import AppConfig, SourceConfig
from bdnews.ingest.homepage import extract_homepage_leads
from bdnews.ingest.rss import parse_feed_bytes
from bdnews.ingest.snippet import extract_lead_snippet
from bdnews.models import NormalizedArticle, SourceRunRecord, SourceStatus
from bdnews.storage import NewsStore

DEFAULT_HEADERS = {
    "User-Agent": "BDNewsLens/1.0 (+local-aggregator)",
    "Accept-Language": "bn,en-US;q=0.9,en;q=0.8",
}

_MAX_SNIPPET_FETCHES_PER_SOURCE = 10


class _DomainLimiter:
    """Global and per-domain concurrency limiters with polite per-host spacing."""

    def __init__(self, max_global: int = 6, polite_delay_s: float = 0.4) -> None:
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


def _is_blocked_response(status_code: int, body: str) -> bool:
    if status_code in {403, 429}:
        return True
    lowered = body[:2000].lower()
    if status_code >= 400 and (
        "cloudflare" in lowered
        or "cf-browser-verification" in lowered
        or "just a moment" in lowered
    ):
        return True
    return False


def _classify_http_status(status_code: int, body: str) -> SourceStatus:
    if _is_blocked_response(status_code, body):
        return "blocked"
    return "parse_error"


async def ingest_source(
    source: SourceConfig,
    store: NewsStore,
    run_id: str,
    client: httpx.AsyncClient,
    limiter: _DomainLimiter,
    now_utc: datetime,
    *,
    persist: bool = True,
) -> tuple[list[NormalizedArticle], SourceRunRecord]:
    """Ingest one portal across Tiers 1-3 with strict fault isolation."""
    if not source.enabled:
        record = SourceRunRecord(
            run_id=run_id,
            source_id=source.id,
            status="disabled",
            articles_found=0,
            new_articles=0,
            latency_ms=0,
            checked_at=now_utc,
        )
        if persist:
            store.record_source_run(record)
        return ([], record)

    t0 = time.monotonic()
    last_etag, last_modified = store.get_last_http_validators(source.id)
    new_etag: str | None = last_etag
    new_last_modified: str | None = last_modified

    rss_articles: list[NormalizedArticle] = []
    tier1_status: SourceStatus | LiteralNotModified | None = None
    errors: list[str] = []

    # Tier 1: RSS / Atom / News Sitemap
    if source.rss_urls:
        tier1_any_ok = False
        tier1_not_modified = False
        tier1_err_status: SourceStatus | None = None

        for idx, rss_url in enumerate(source.rss_urls):
            req_headers: dict[str, str] = {}
            if idx == 0:
                if last_etag:
                    req_headers["If-None-Match"] = last_etag
                if last_modified:
                    req_headers["If-Modified-Since"] = last_modified

            try:
                resp = await limiter.get(client, rss_url, headers=req_headers or None)
            except httpx.TimeoutException as exc:
                tier1_err_status = tier1_err_status or "timeout"
                errors.append(f"RSS timeout ({rss_url}): {exc}")
                continue
            except httpx.HTTPError as exc:
                tier1_err_status = tier1_err_status or "parse_error"
                errors.append(f"RSS HTTP error ({rss_url}): {exc}")
                continue

            if resp.status_code == 304:
                tier1_not_modified = True
                tier1_any_ok = True
                continue

            if resp.status_code >= 400:
                err_kind = _classify_http_status(resp.status_code, resp.text)
                tier1_err_status = err_kind
                errors.append(f"RSS HTTP {resp.status_code} ({rss_url})")
                continue

            try:
                parsed = parse_feed_bytes(resp.content, source, now_utc)
                rss_articles.extend(parsed)
                tier1_any_ok = True
                if idx == 0:
                    new_etag = resp.headers.get("etag") or new_etag
                    new_last_modified = resp.headers.get("last-modified") or new_last_modified
            except ValueError as exc:
                tier1_err_status = tier1_err_status or "parse_error"
                errors.append(f"RSS parse error ({rss_url}): {exc}")

        if tier1_any_ok:
            tier1_status = "ok"
        elif tier1_not_modified:
            tier1_status = "ok"
        else:
            tier1_status = tier1_err_status or "parse_error"

    # Tier 2: Homepage leads (prominence signal + fallback)
    homepage_leads: list[NormalizedArticle] = []
    tier2_status: SourceStatus | None = None
    if source.homepage_url:
        try:
            home_resp = await limiter.get(client, source.homepage_url)
            if home_resp.status_code >= 400:
                tier2_status = _classify_http_status(home_resp.status_code, home_resp.text)
                errors.append(f"Homepage HTTP {home_resp.status_code}")
            else:
                homepage_leads = extract_homepage_leads(home_resp.text, source, now_utc)
                if homepage_leads:
                    tier2_status = "ok"
                else:
                    tier2_status = "parse_error"
                    errors.append("Homepage yielded zero matching lead links")
        except httpx.TimeoutException as exc:
            tier2_status = "timeout"
            errors.append(f"Homepage timeout: {exc}")
        except httpx.HTTPError as exc:
            tier2_status = "parse_error"
            errors.append(f"Homepage HTTP error: {exc}")

    # Merge Tier 1 RSS and Tier 2 Homepage leads
    merged_by_id: dict[str, NormalizedArticle] = {}
    for article in rss_articles:
        merged_by_id[article.id] = article

    for lead in homepage_leads:
        existing = merged_by_id.get(lead.id)
        if existing is not None:
            if existing.homepage_rank is None or (
                lead.homepage_rank is not None and lead.homepage_rank < existing.homepage_rank
            ):
                existing.homepage_rank = lead.homepage_rank
        else:
            merged_by_id[lead.id] = lead

    merged = list(merged_by_id.values())

    # Tier 3: On-demand lead snippet fetch for items missing summaries
    if source.fetch_lead_snippet and merged:
        cached_snippets = store.get_snippets_by_ids([art.id for art in merged])
        candidates: list[NormalizedArticle] = []
        for art in merged:
            cached = cached_snippets.get(art.id, "")
            if len(cached) > len(art.snippet):
                art.snippet = cached
            if len(art.snippet) < 40:
                candidates.append(art)

        candidates.sort(key=lambda a: (a.homepage_rank if a.homepage_rank is not None else 999))
        for art in candidates[:_MAX_SNIPPET_FETCHES_PER_SOURCE]:
            try:
                art_resp = await limiter.get(client, art.url)
                if art_resp.status_code < 400:
                    extracted = await asyncio.to_thread(extract_lead_snippet, art_resp.text, 400)
                    if len(extracted) > len(art.snippet):
                        art.snippet = extracted
            except httpx.HTTPError:
                continue

    # Persist articles if requested
    articles_found = len(merged)
    new_articles = 0
    if persist and merged:
        _, new_articles = store.upsert_articles(merged)

    # Determine final per-source health status
    final_status: SourceStatus
    if tier1_status == "ok" and (tier2_status in {None, "ok"}):
        final_status = "ok"
    elif tier1_status is None and tier2_status == "ok":
        final_status = "ok"
    elif merged and (
        tier1_status not in {None, "ok"} or tier2_status not in {None, "ok"}
    ):
        final_status = "partial"
    elif tier1_status == "ok" and not merged:
        # 304 Not Modified or quiet RSS feed with no homepage error
        final_status = "ok" if tier2_status in {None, "ok"} else "partial"
    else:
        final_status = (
            tier1_status
            if tier1_status not in {None, "ok"}
            else (tier2_status or "parse_error")
        )

    latency_ms = int((time.monotonic() - t0) * 1000)
    record = SourceRunRecord(
        run_id=run_id,
        source_id=source.id,
        status=final_status,
        articles_found=articles_found,
        new_articles=new_articles,
        etag=new_etag,
        last_modified=new_last_modified,
        latency_ms=latency_ms,
        error_message="; ".join(errors) if errors else None,
        checked_at=now_utc,
    )
    if persist:
        store.record_source_run(record)

    return (merged, record)


LiteralNotModified = str


async def ingest_all_sources(
    config: AppConfig,
    store: NewsStore,
    run_id: str,
    client: httpx.AsyncClient | None = None,
    polite_delay_s: float = 0.4,
    persist: bool = True,
    now_utc: datetime | None = None,
) -> tuple[list[NormalizedArticle], list[SourceRunRecord]]:
    """Fetch all configured portals concurrently with strict per-source fault isolation."""
    timestamp = now_utc or datetime.now(UTC)
    limiter = _DomainLimiter(max_global=6, polite_delay_s=polite_delay_s)

    owns_client = client is None
    if owns_client:
        timeout = httpx.Timeout(connect=5.0, read=15.0, write=5.0, pool=5.0)
        http_client = httpx.AsyncClient(
            headers=DEFAULT_HEADERS,
            timeout=timeout,
            follow_redirects=True,
            max_redirects=5,
        )
    else:
        http_client = client

    try:
        tasks = [
            ingest_source(
                source=source,
                store=store,
                run_id=run_id,
                client=http_client,
                limiter=limiter,
                now_utc=timestamp,
                persist=persist,
            )
            for source in config.sources
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        if owns_client:
            await http_client.aclose()

    all_articles: list[NormalizedArticle] = []
    records: list[SourceRunRecord] = []

    for source, outcome in zip(config.sources, results, strict=True):
        if isinstance(outcome, BaseException):
            record = SourceRunRecord(
                run_id=run_id,
                source_id=source.id,
                status="parse_error",
                articles_found=0,
                new_articles=0,
                latency_ms=0,
                error_message=str(outcome),
                checked_at=timestamp,
            )
            if persist:
                store.record_source_run(record)
            records.append(record)
        else:
            articles, record = outcome
            all_articles.extend(articles)
            records.append(record)

    return (all_articles, records)
