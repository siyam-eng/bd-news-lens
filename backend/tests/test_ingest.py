"""Offline tests for the 3-tier async ingestion engine using saved fixtures and respx."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import respx

from bdnews.config import AppConfig, PerspectiveMeta, SourceConfig
from bdnews.ingest.fetcher import ingest_all_sources
from bdnews.storage import NewsStore

FIXTURES = Path(__file__).parent / "fixtures"


def _build_test_config(sources: list[SourceConfig]) -> AppConfig:
    return AppConfig(
        perspectives={
            "mainstream_liberal": PerspectiveMeta(
                label_en="Mainstream Civic",
                label_bn="মূলধারা",
                color="#2563eb",
            ),
            "business_economic": PerspectiveMeta(
                label_en="Business",
                label_bn="ব্যবসা",
                color="#7c3aed",
            ),
        },
        sources=sources,
    )


def _bangla_source(source_id: str = "prothom_alo", enabled: bool = True) -> SourceConfig:
    return SourceConfig(
        id=source_id,
        name="Prothom Alo",
        name_bn="প্রথম আলো",
        language="bn",
        category="bangla_daily",
        perspective="mainstream_liberal",
        enabled=enabled,
        rss_urls=["https://www.prothomalo.com/feed"],
        homepage_url="https://www.prothomalo.com/",
        fetch_lead_snippet=True,
    )


def _english_source(source_id: str = "daily_star") -> SourceConfig:
    return SourceConfig(
        id=source_id,
        name="The Daily Star",
        name_bn="দ্য ডেইলি স্টার",
        language="en",
        category="english_daily",
        perspective="mainstream_liberal",
        rss_urls=["https://www.thedailystar.net/frontpage/rss.xml"],
        homepage_url=None,
        fetch_lead_snippet=False,
    )


@respx.mock
async def test_ingest_merges_rss_homepage_rank_and_tier3_snippets(tmp_path: Path) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    rss_bn = (FIXTURES / "rss_bangla_sample.xml").read_bytes()
    home_bn = (FIXTURES / "homepage_bangla_sample.html").read_text(encoding="utf-8")
    art_html = (FIXTURES / "article_lead_sample.html").read_text(encoding="utf-8")

    respx.get("https://www.prothomalo.com/feed").mock(
        return_value=httpx.Response(200, content=rss_bn, headers={"ETag": '"v1"'})
    )
    respx.get("https://www.prothomalo.com/").mock(
        return_value=httpx.Response(200, text=home_bn)
    )
    respx.get("https://www.prothomalo.com/bangladesh/crime/joint-drive").mock(
        return_value=httpx.Response(200, text=art_html)
    )
    respx.get("https://www.prothomalo.com/bangladesh/capital/dhaka-metro-schedule-update").mock(
        return_value=httpx.Response(404)
    )

    cfg = _build_test_config([_bangla_source()])
    with NewsStore(tmp_path / "news.db") as store:
        articles, records = await ingest_all_sources(
            cfg, store, run_id="run1", polite_delay_s=0.0, now_utc=now
        )

        assert len(records) == 1
        assert records[0].status == "ok"
        assert records[0].etag == '"v1"'
        # 2 RSS items + 1 homepage-only metro item (external facebook.com link skipped)
        assert records[0].articles_found == 3
        assert records[0].new_articles == 3

        by_url = {a.url: a for a in articles}
        policy_art = by_url["https://www.prothomalo.com/business/bank/policy-rate-hike"]
        assert policy_art.homepage_rank == 1

        metro_art = by_url[
            "https://www.prothomalo.com/bangladesh/capital/dhaka-metro-schedule-update"
        ]
        assert metro_art.homepage_rank == 2

        drive_art = by_url["https://www.prothomalo.com/bangladesh/crime/joint-drive"]
        assert len(drive_art.snippet) >= 40
        assert "\u200d" in drive_art.title

        # Second run with 304 Not Modified preserves validators and captures homepage rank cleanly
        respx.get("https://www.prothomalo.com/feed").mock(return_value=httpx.Response(304))
        articles2, records2 = await ingest_all_sources(
            cfg, store, run_id="run2", polite_delay_s=0.0, now_utc=now
        )
        assert records2[0].status == "ok"
        assert records2[0].etag == '"v1"'
        assert len(articles2) == 2


@respx.mock
async def test_ingest_falls_back_to_homepage_and_isolates_timeouts(tmp_path: Path) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    home_bn = (FIXTURES / "homepage_bangla_sample.html").read_text(encoding="utf-8")
    rss_en = (FIXTURES / "rss_english_sample.xml").read_bytes()

    # Source 1: RSS blocked (403), Homepage works -> partial
    respx.get("https://www.prothomalo.com/feed").mock(return_value=httpx.Response(403))
    respx.get("https://www.prothomalo.com/").mock(return_value=httpx.Response(200, text=home_bn))
    respx.get("https://www.prothomalo.com/business/bank/policy-rate-hike").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://www.prothomalo.com/bangladesh/capital/dhaka-metro-schedule-update").mock(
        return_value=httpx.Response(404)
    )

    # Source 2: Times out completely
    slow_source = SourceConfig(
        id="slow_portal",
        name="Slow Portal",
        name_bn="ধীর পোর্টাল",
        language="bn",
        category="online_portal",
        perspective="mainstream_liberal",
        rss_urls=["https://slow.example.com/feed"],
        homepage_url=None,
        fetch_lead_snippet=False,
    )
    respx.get("https://slow.example.com/feed").mock(side_effect=httpx.ReadTimeout("timed out"))

    # Source 3: Succeeds normally despite sibling failure
    respx.get("https://www.thedailystar.net/frontpage/rss.xml").mock(
        return_value=httpx.Response(200, content=rss_en)
    )

    # Source 4: Disabled
    disabled_source = _bangla_source(source_id="disabled_portal", enabled=False)

    cfg = _build_test_config(
        [_bangla_source(), slow_source, _english_source(), disabled_source]
    )
    with NewsStore(tmp_path / "news.db") as store:
        articles, records = await ingest_all_sources(
            cfg, store, run_id="run_iso", polite_delay_s=0.0, now_utc=now
        )

    rec_by_id = {r.source_id: r for r in records}
    assert rec_by_id["prothom_alo"].status == "partial"
    assert rec_by_id["prothom_alo"].articles_found == 2
    assert rec_by_id["slow_portal"].status == "timeout"
    assert rec_by_id["daily_star"].status == "ok"
    assert rec_by_id["daily_star"].articles_found == 1
    assert rec_by_id["disabled_portal"].status == "disabled"
    assert len(articles) == 3
