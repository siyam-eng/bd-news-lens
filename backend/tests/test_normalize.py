"""Tests for Bangla/English text, URL, snippet, and timestamp normalization."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from bdnews.ingest.normalize import (
    article_id_for_url,
    canonicalize_url,
    normalize_text,
    parse_published_at,
    truncate_snippet,
)


def test_normalize_text_preserves_bangla_zwj_zwnj_and_strips_bom() -> None:
    raw = "\ufeff  র\u200d্যাব ও পুলিশ \u200b অভিযান &amp; তদন্ত\u00ad   "
    cleaned = normalize_text(raw)

    assert cleaned == "র\u200d্যাব ও পুলিশ অভিযান & তদন্ত"
    assert "\u200d" in cleaned
    assert "\ufeff" not in cleaned
    assert "\u200b" not in cleaned
    assert "\u00ad" not in cleaned


def test_normalize_text_preserves_zwnj() -> None:
    text = "হ\u200c্যাঁ, এটি পরীক্ষামূলক"
    assert normalize_text(text) == text


def test_canonicalize_url_strips_tracking_and_rejects_unsafe_schemes() -> None:
    canon = canonicalize_url(
        "HTTPS://WWW.ProthomAlo.com/bangladesh/news/?utm_source=fb&fbclid=123&id=42#top"
    )
    assert canon == "https://www.prothomalo.com/bangladesh/news?id=42"
    assert len(article_id_for_url(canon)) == 24
    assert article_id_for_url(canon) == article_id_for_url(canon)

    rel = canonicalize_url("/business/economy/?amp=1", base_url="https://www.thedailystar.net/")
    assert rel == "https://www.thedailystar.net/business/economy"

    with pytest.raises(ValueError, match="Unsupported URL scheme"):
        canonicalize_url("javascript:alert(1)")

    with pytest.raises(ValueError, match="Unsupported URL scheme"):
        canonicalize_url("data:text/html,hi")


def test_parse_published_at_handles_bangla_dates_bdt_and_relative() -> None:
    fallback = datetime(2026, 11, 25, 10, 0, 0, tzinfo=UTC)

    # 14:30 BDT (+06:00) == 08:30 UTC
    dt_bn = parse_published_at("২৫ নভেম্বর ২০২৬, ১৪:৩০", fallback)
    assert dt_bn == datetime(2026, 11, 25, 8, 30, 0, tzinfo=UTC)

    # Naive English timestamp defaults to Asia/Dhaka (+06:00)
    dt_en_naive = parse_published_at("25 Nov 2026 14:30", fallback)
    assert dt_en_naive == datetime(2026, 11, 25, 8, 30, 0, tzinfo=UTC)

    # Explicit timezone offset preserved and converted to UTC
    dt_rfc = parse_published_at("Wed, 25 Nov 2026 14:30:00 +0600", fallback)
    assert dt_rfc == datetime(2026, 11, 25, 8, 30, 0, tzinfo=UTC)

    # Relative Bangla & English strings
    assert parse_published_at("২ ঘণ্টা আগে", fallback) == datetime(2026, 11, 25, 8, 0, 0, tzinfo=UTC)
    assert parse_published_at("30 minutes ago", fallback) == datetime(
        2026, 11, 25, 9, 30, 0, tzinfo=UTC
    )
    assert parse_published_at(None, fallback) == fallback


def test_truncate_snippet_respects_word_boundary() -> None:
    words = ["বাংলাদেশ"] * 60
    raw = "<p>" + " ".join(words) + "</p>"
    snippet = truncate_snippet(raw, max_chars=100)

    assert len(snippet) <= 100
    assert snippet.endswith("বাংলাদেশ")
    assert "<p>" not in snippet
