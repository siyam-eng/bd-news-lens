"""Tests for SQLite WAL NewsStore persistence, caching, and pruning."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from bdnews.models import ClusterAnalysisItem, NormalizedArticle, SourceRunRecord
from bdnews.storage import NewsStore


def _make_article(
    aid: str,
    url: str,
    published_at: datetime,
    *,
    snippet: str = "Initial snippet",
    homepage_rank: int | None = None,
) -> NormalizedArticle:
    return NormalizedArticle(
        id=aid,
        source_id="prothom_alo",
        org_group="prothom_alo",
        language="bn",
        url=url,
        title="শিরোনাম",
        snippet=snippet,
        homepage_rank=homepage_rank,
        published_at=published_at,
        fetched_at=published_at,
    )


def test_upsert_deduplicates_and_keeps_best_homepage_rank(tmp_path: Path) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    with NewsStore(tmp_path / "news.db") as store:
        a1 = _make_article("id1", "https://example.com/1", now, snippet="short", homepage_rank=5)
        assert store.upsert_articles([a1]) == (1, 1)

        # Second upsert with worse rank (9) but longer snippet should keep rank 5 and new snippet.
        a1_upd = _make_article(
            "id1",
            "https://example.com/1",
            now,
            snippet="Much longer informative snippet about Bangladesh economy",
            homepage_rank=9,
        )
        assert store.upsert_articles([a1_upd]) == (1, 0)

        # Third upsert with better rank (1) upgrades rank to 1.
        a1_top = _make_article("id1", "https://example.com/1", now, snippet="tiny", homepage_rank=1)
        assert store.upsert_articles([a1_top]) == (1, 0)

        active = store.get_active_articles(window_hours=36, now_utc=now)
        assert len(active) == 1
        assert active[0].homepage_rank == 1
        assert active[0].snippet.startswith("Much longer")


def test_embeddings_roundtrip_and_missing_lookup(tmp_path: Path) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    with NewsStore(tmp_path / "news.db") as store:
        a1 = _make_article("id1", "https://example.com/1", now)
        a2 = _make_article("id2", "https://example.com/2", now)
        store.upsert_articles([a1, a2])

        assert store.get_missing_embedding_ids(["id1", "id2"], "gemini-embedding-2") == [
            "id1",
            "id2",
        ]

        vec1 = np.array([0.6, 0.8, 0.0], dtype=np.float32)
        store.save_embeddings({"id1": vec1}, "gemini-embedding-2", now_utc=now)

        assert store.get_missing_embedding_ids(["id1", "id2"], "gemini-embedding-2") == ["id2"]
        loaded = store.load_embeddings(["id1", "id2"], "gemini-embedding-2")
        assert list(loaded.keys()) == ["id1"]
        assert np.allclose(loaded["id1"], vec1, atol=1e-6)


def test_cluster_analysis_cache_isolated_by_model(tmp_path: Path) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    item = ClusterAnalysisItem(
        cluster_id="c_abc",
        headline_en="Policy rate raised",
        headline_bn="নীতি সুদহার বৃদ্ধি",
        summary_en="Bangladesh Bank raised the policy rate. Markets reacted cautiously.",
        summary_bn="বাংলাদেশ ব্যাংক নীতি সুদহার বাড়িয়েছে। বাজারে সতর্ক প্রতিক্রিয়া দেখা গেছে।",
        topic="Economy",
        significance=4,
        is_low_value=False,
        framing_en=["TBS emphasized SME borrowing costs."],
        framing_bn=["টিবিএস ক্ষুদ্র উদ্যোক্তাদের ঋণ ব্যয় তুলে ধরেছে।"],
    )

    with NewsStore(tmp_path / "news.db") as store:
        store.save_cluster_analysis("gemini-4-neon", "hash123", item, now_utc=now)
        hit = store.get_cluster_analysis("gemini-4-neon", "hash123")
        assert hit == item
        assert store.get_cluster_analysis("gemini-4-hydrogen", "hash123") is None


def test_pruning_cascades_embeddings_and_retains_http_validators(tmp_path: Path) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    old_time = now - timedelta(days=10)
    old_analysis_time = now - timedelta(days=20)

    with NewsStore(tmp_path / "news.db") as store:
        old_art = _make_article("old1", "https://example.com/old", old_time)
        fresh_art = _make_article("new1", "https://example.com/new", now)
        store.upsert_articles([old_art, fresh_art])
        store.save_embeddings(
            {"old1": np.ones(4, dtype=np.float32), "new1": np.ones(4, dtype=np.float32)},
            "gemini-embedding-2",
            now_utc=now,
        )

        item = ClusterAnalysisItem(
            cluster_id="c_old",
            headline_en="Old",
            headline_bn="পুরনো",
            summary_en="Old summary sentence one. Sentence two.",
            summary_bn="পুরনো সারসংক্ষেপ এক। বাক্য দুই।",
            topic="Other",
            significance=2,
            is_low_value=False,
            framing_en=[],
            framing_bn=[],
        )
        store.save_cluster_analysis("gemini-4-neon", "oldhash", item, now_utc=old_analysis_time)

        for i in range(4):
            store.record_source_run(
                SourceRunRecord(
                    run_id=f"run_{i}",
                    source_id="prothom_alo",
                    status="ok",
                    articles_found=10,
                    new_articles=2,
                    etag=f'"etag-{i}"' if i == 2 else None,
                    last_modified="Wed, 25 Nov 2026 08:00:00 GMT" if i == 2 else None,
                    latency_ms=100,
                    checked_at=now - timedelta(hours=4 - i),
                )
            )

        stats = store.prune_old_data(now_utc=now, article_days=7, analysis_days=14, keep_runs=2)
        assert stats["articles_deleted"] == 1
        assert stats["analyses_deleted"] == 1
        assert stats["source_runs_deleted"] == 2

        assert store.load_embeddings(["old1", "new1"], "gemini-embedding-2").keys() == {"new1"}
        assert store.get_cluster_analysis("gemini-4-neon", "oldhash") is None
        assert store.get_last_http_validators("prothom_alo") == (
            '"etag-2"',
            "Wed, 25 Nov 2026 08:00:00 GMT",
        )
