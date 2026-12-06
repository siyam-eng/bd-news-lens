"""Tests for SQLite WAL NewsStore persistence, caching, and pruning."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from bdnews.models import ClusterAnalysisItem, NormalizedArticle, SourceRunRecord
from bdnews.storage import (
    _POSTGRES_SCHEMA_STATEMENTS,
    _SQLITE_SCHEMA_STATEMENTS,
    NEWS_TABLE_SPECS,
    NewsStore,
)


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


def test_composite_embedding_pk_migration_and_cooldowns(tmp_path: Path) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    db_path = tmp_path / "legacy.db"

    # Simulate pre-upgrade DB with single-column PRIMARY KEY on embeddings(article_id)
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE articles (
            id TEXT PRIMARY KEY, source_id TEXT NOT NULL, org_group TEXT NOT NULL,
            language TEXT NOT NULL, url TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
            snippet TEXT NOT NULL DEFAULT '', section TEXT, homepage_rank INTEGER,
            published_at TEXT NOT NULL, fetched_at TEXT NOT NULL, last_seen_at TEXT NOT NULL
        );
        CREATE TABLE embeddings (
            article_id TEXT PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
            model TEXT NOT NULL, dims INTEGER NOT NULL,
            vector BLOB NOT NULL, created_at TEXT NOT NULL
        );
        """
    )
    v_old = np.array([1.0, 0.0], dtype="<f4")
    conn.execute(
        "INSERT INTO articles VALUES ('a1','s','s','en','https://x/1','T','','',NULL,"
        "'2026-11-25T09:00:00Z','2026-11-25T09:00:00Z','2026-11-25T09:00:00Z')"
    )
    conn.execute(
        "INSERT INTO embeddings VALUES ('a1','gemini-embedding-2',2,?,'2026-11-25T09:00:00Z')",
        (v_old.tobytes(),),
    )
    conn.commit()
    conn.close()

    with NewsStore(db_path) as store:
        # Both embedding models coexist for the same article_id after migration
        v_alt = np.array([0.0, 1.0], dtype="<f4")
        store.save_embeddings({"a1": v_alt}, "gemini-embedding-001", now_utc=now)
        assert np.allclose(
            store.load_embeddings(["a1"], "gemini-embedding-2")["a1"], v_old
        )
        assert np.allclose(
            store.load_embeddings(["a1"], "gemini-embedding-001")["a1"], v_alt
        )

        # Cooldown tracking & expiry
        store.set_model_cooldown("gemini-4-neon", now + timedelta(hours=1), "limit_0", now_utc=now)
        store.set_model_cooldown(
            "gemini-4-hydrogen", now - timedelta(seconds=5), "expired", now_utc=now
        )
        assert store.is_model_in_cooldown("gemini-4-neon", now_utc=now) is True
        assert store.is_model_in_cooldown("gemini-4-hydrogen", now_utc=now) is False
        assert list(store.get_active_cooldowns(now_utc=now).keys()) == ["gemini-4-neon"]
        assert store.clear_expired_cooldowns(now_utc=now) == 1

        # Cross-model cluster analysis preference lookup
        item_lite = ClusterAnalysisItem(
            cluster_id="c1",
            headline_en="Lite headline",
            headline_bn="লাইট শিরোনাম",
            summary_en="Summary one. Summary two.",
            summary_bn="বাক্য এক। বাক্য দুই।",
            topic="Economy",
            significance=3,
            is_low_value=False,
            framing_en=["Outlet A framed..."],
            framing_bn=["মাধ্যম ক..."],
        )
        item_pro = item_lite.model_copy(update={"headline_en": "Pro headline"})
        store.save_cluster_analysis("gemma-4-26b-a4b-it", "chash", item_lite, now_utc=now)
        store.save_cluster_analysis("gemini-3.6-flash", "chash", item_pro, now_utc=now)

        best = store.get_best_cluster_analysis(
            "chash", ["gemini-4-neon", "gemini-3.6-flash", "gemma-4-26b-a4b-it"]
        )
        assert best is not None
        assert best[0] == "gemini-3.6-flash"
        assert best[1].headline_en == "Pro headline"


def test_news_table_specs_match_ddl_and_postgres_bytea() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        for stmt in _SQLITE_SCHEMA_STATEMENTS:
            conn.execute(stmt)
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert tables == {spec.name for spec in NEWS_TABLE_SPECS}

        for spec in NEWS_TABLE_SPECS:
            info = conn.execute(f"PRAGMA table_info({spec.name})").fetchall()
            ddl_cols = tuple(row["name"] for row in info)
            ddl_pks = tuple(
                row["name"]
                for row in sorted(info, key=lambda r: int(r["pk"]))
                if int(row["pk"]) > 0
            )
            assert ddl_cols == spec.columns
            assert ddl_pks == spec.conflict_cols
    finally:
        conn.close()

    by_name = {spec.name: spec for spec in NEWS_TABLE_SPECS}
    assert by_name["embeddings"].byte_cols == frozenset({"vector"})
    assert len(_POSTGRES_SCHEMA_STATEMENTS) == len(_SQLITE_SCHEMA_STATEMENTS)
    assert _POSTGRES_SCHEMA_STATEMENTS[:-1] == _SQLITE_SCHEMA_STATEMENTS[:-1]
    assert "vector          BLOB NOT NULL" in _SQLITE_SCHEMA_STATEMENTS[-1]
    assert "vector          BYTEA NOT NULL" in _POSTGRES_SCHEMA_STATEMENTS[-1]
    assert (
        _POSTGRES_SCHEMA_STATEMENTS[-1].replace("BYTEA", "BLOB")
        == _SQLITE_SCHEMA_STATEMENTS[-1]
    )


def test_news_store_database_url_none_ignores_env(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@ep-env-pooler/neondb")
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://user:pass@ep-env/neondb")
    with NewsStore(tmp_path / "isolated.db", database_url=None) as store:
        assert store.backend == "sqlite"
        assert store.db_path == tmp_path / "isolated.db"
