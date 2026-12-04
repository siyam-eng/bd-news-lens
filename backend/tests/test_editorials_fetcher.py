"""Offline tests for the async editorial fetcher using respx mocks."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import respx

from bdnews.editorials.config import (
    EditorialsConfig,
    EditorialSettings,
    EditorialSourceConfig,
    EditorialThemeConfig,
)
from bdnews.editorials.fetcher import (
    EmptyExtractionError,
    UpstreamFetchError,
    fetch_all_editorial_sources,
    fetch_and_extract_url,
)
from bdnews.editorials.storage import EditorialStore


def _long_body(topic_sentence: str, repeat: int = 22) -> str:
    para = f"{topic_sentence} " + " ".join(
        ["Policy analysts emphasize structural reforms, accountability, and sustainable growth."]
        * repeat
    )
    return para


def _test_cfg() -> EditorialsConfig:
    return EditorialsConfig(
        settings=EditorialSettings(
            min_word_count=120,
            max_articles_per_source=10,
            polite_delay_seconds=0.0,
            timeout_seconds=10.0,
        ),
        themes=[
            EditorialThemeConfig(
                id="economy_ldc",
                label="Economy, LDC & Development",
                color="#0b6b4f",
                keywords=["LDC graduation", "inflation", "Bangladesh Bank"],
            )
        ],
        sources=[
            EditorialSourceConfig(
                id="rss_source",
                name="Sample RSS",
                scope="bangladesh",
                kind="rss",
                rss_url="https://rss.example.com/feed.xml",
            ),
            EditorialSourceConfig(
                id="rss_inline_source",
                name="Inline RSS",
                scope="international",
                kind="rss",
                rss_url="https://inline.example.com/feed.xml",
                prefer_rss_content=True,
            ),
            EditorialSourceConfig(
                id="html_source",
                name="Sample HTML Opinion",
                scope="international",
                kind="html",
                section_url="https://opinion.example.com/opinion/",
                link_selector='a[href*="/opinions/"]',
                url_include_pattern="/opinions/",
            ),
            EditorialSourceConfig(
                id="timeout_source",
                name="Timeout Source",
                scope="international",
                kind="rss",
                rss_url="https://slow.example.com/feed.xml",
            ),
        ],
    )


@respx.mock
async def test_fetch_all_dedupes_urls_prefers_rss_filters_short_and_isolates_errors(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 4, 5, 0, tzinfo=UTC)
    cfg = _test_cfg()

    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Opinion</title>
      <item>
        <title>Inflation and LDC graduation outlook</title>
        <link>https://rss.example.com/editorial/1</link>
        <pubDate>Thu, 03 Dec 2026 08:00:00 GMT</pubDate>
      </item>
      <item>
        <title>Too short note</title>
        <link>https://rss.example.com/editorial/short</link>
        <pubDate>Thu, 03 Dec 2026 07:00:00 GMT</pubDate>
      </item>
    </channel></rss>
    """
    inline_body = _long_body("Bangladesh Bank stability matters.")
    inline_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Crisis</title>
      <item>
        <title>Inline Full Editorial</title>
        <link>https://inline.example.com/report/1</link>
        <description><![CDATA[<p>{inline_body}</p>]]></description>
      </item>
    </channel></rss>
    """
    section_html = """
    <html><body>
      <a href="/opinions/2026/global-trade">Global Trade Shift</a>
      <a href="/news/unrelated">Unrelated News</a>
    </body></html>
    """
    article1_html = (
        f"<html><body><article><h1>Inflation and LDC graduation outlook</h1>"
        f"<p>{_long_body('Bangladesh Bank must tame inflation ahead of LDC graduation.')}</p>"
        f"</article></body></html>"
    )
    short_html = (
        "<html><body><article><p>Only ten words in this short editorial stub.</p>"
        "</article></body></html>"
    )
    html_art_html = (
        f"<html><body><article><h1>Global Trade Shift</h1>"
        f"<p>{_long_body('Global tariffs reshape Asian supply chains.')}</p>"
        f"</article></body></html>"
    )

    respx.get("https://rss.example.com/feed.xml").mock(
        return_value=httpx.Response(200, text=rss_xml)
    )
    art1_route = respx.get("https://rss.example.com/editorial/1").mock(
        return_value=httpx.Response(200, text=article1_html)
    )
    respx.get("https://rss.example.com/editorial/short").mock(
        return_value=httpx.Response(200, text=short_html)
    )

    respx.get("https://inline.example.com/feed.xml").mock(
        return_value=httpx.Response(200, text=inline_xml)
    )
    inline_page_route = respx.get("https://inline.example.com/report/1").mock(
        return_value=httpx.Response(500)
    )

    respx.get("https://opinion.example.com/opinion/").mock(
        return_value=httpx.Response(200, text=section_html)
    )
    respx.get("https://opinion.example.com/opinions/2026/global-trade").mock(
        return_value=httpx.Response(200, text=html_art_html)
    )
    respx.get("https://slow.example.com/feed.xml").mock(
        side_effect=httpx.ReadTimeout("timeout")
    )

    with EditorialStore(tmp_path / "ed.db") as store:
        records = await fetch_all_editorial_sources(cfg, store, polite_delay_s=0.0, now_utc=now)
        by_id = {r.source_id: r for r in records}

        assert by_id["rss_source"].status == "ok"
        assert by_id["rss_source"].articles_found == 2
        assert by_id["rss_source"].new_articles == 1  # short filtered out

        assert by_id["rss_inline_source"].status == "ok"
        assert by_id["rss_inline_source"].new_articles == 1
        assert inline_page_route.call_count == 0  # used RSS content directly

        assert by_id["html_source"].status == "ok"
        assert by_id["html_source"].new_articles == 1

        assert by_id["timeout_source"].status == "timeout"

        # Second run must deduplicate known URLs BEFORE fetching article HTML.
        prev_calls = art1_route.call_count
        records2 = await fetch_all_editorial_sources(cfg, store, polite_delay_s=0.0, now_utc=now)
        assert art1_route.call_count == prev_calls
        by_id2 = {r.source_id: r for r in records2}
        assert by_id2["rss_source"].new_articles == 0


@respx.mock
async def test_fetch_and_extract_url_preview_and_errors() -> None:
    cfg = _test_cfg()

    respx.get("https://www.thedailystar.net/opinion/test-piece").mock(
        return_value=httpx.Response(
            200,
            text=(
                "<html><head><title>Remittance Surge</title></head>"
                "<body><article><p>Remittance inflows rose in FY26 supporting reserves.</p>"
                "</article></body></html>"
            ),
        )
    )
    preview = await fetch_and_extract_url(
        "https://www.thedailystar.net/opinion/test-piece",
        cfg,
        scope="bangladesh",
    )
    assert preview.title == "Remittance Surge"
    assert preview.scope == "bangladesh"
    assert len(preview.paragraphs) >= 1

    respx.get("https://example.org/empty").mock(
        return_value=httpx.Response(200, text="<html><body></body></html>")
    )
    try:
        await fetch_and_extract_url("https://example.org/empty", cfg)
        raise AssertionError("Expected EmptyExtractionError")
    except EmptyExtractionError:
        pass

    respx.get("https://example.org/fail").mock(return_value=httpx.Response(503))
    try:
        await fetch_and_extract_url("https://example.org/fail", cfg)
        raise AssertionError("Expected UpstreamFetchError")
    except UpstreamFetchError:
        pass
