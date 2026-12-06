"""Tests for Neon Postgres / SQLite database utilities and SQL translation."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest
from fake_pg import FakePgDriver

from bdnews.db import (
    MODEL_COOLDOWN_CONFLICT_UPDATE,
    Database,
    TableSpec,
    copy_sqlite_table,
    from_iso_utc,
    import_sqlite_to_postgres,
    is_postgres_url,
    json_array_contains_expr,
    load_project_env,
    resolve_database_urls,
    resolve_store_target,
    to_iso_utc,
    translate_qmark_to_pyformat,
    verify_postgres_schema,
)


def test_translate_qmark_to_pyformat_preserves_quotes_and_escapes_percent() -> None:
    sql = "SELECT * FROM articles WHERE title = ? AND snippet = '100% ready?' AND tag LIKE ?;"
    translated = translate_qmark_to_pyformat(sql)
    assert translated == (
        "SELECT * FROM articles WHERE title = %s AND snippet = '100%% ready?' AND tag LIKE %s;"
    )


def test_translate_qmark_to_pyformat_handles_escaped_single_quotes() -> None:
    sql = "SELECT id FROM articles WHERE title = 'what''s next?' AND id = ?"
    assert (
        translate_qmark_to_pyformat(sql)
        == "SELECT id FROM articles WHERE title = 'what''s next?' AND id = %s"
    )


def test_is_postgres_url_and_resolve_database_urls(monkeypatch) -> None:
    assert is_postgres_url("postgresql://user:pass@ep-demo-pooler.aws.neon.tech/neondb")
    assert is_postgres_url("postgres://user:pass@localhost/db")
    assert not is_postgres_url("data/news.db")
    assert not is_postgres_url("")
    assert not is_postgres_url(None)

    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://user:pass@ep-demo-pooler.aws.neon.tech/neondb?sslmode=require",
    )
    monkeypatch.delenv("DATABASE_URL_UNPOOLED", raising=False)
    pooled, unpooled = resolve_database_urls()
    assert pooled == "postgresql://user:pass@ep-demo-pooler.aws.neon.tech/neondb?sslmode=require"
    assert unpooled == pooled

    monkeypatch.setenv(
        "DATABASE_URL_UNPOOLED",
        "postgresql://user:pass@ep-demo.aws.neon.tech/neondb?sslmode=require",
    )
    pooled2, unpooled2 = resolve_database_urls()
    assert pooled2 != unpooled2
    assert "-pooler" not in (unpooled2 or "")


def test_load_project_env_precedence(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("BDNEWS_TEST_VAR", raising=False)
    monkeypatch.delenv("BDNEWS_TEST_OVERRIDE", raising=False)

    (tmp_path / ".env").write_text(
        "BDNEWS_TEST_VAR=from_dotenv\nBDNEWS_TEST_OVERRIDE=dotenv_val\n",
        encoding="utf-8",
    )
    (tmp_path / ".env.local").write_text(
        "BDNEWS_TEST_VAR=from_local\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("BDNEWS_TEST_OVERRIDE", "from_process")

    config_file = tmp_path / "config" / "sources.yaml"
    config_file.parent.mkdir(parents=True)
    config_file.write_text("", encoding="utf-8")

    load_project_env(config_file)
    import os

    assert os.getenv("BDNEWS_TEST_VAR") == "from_local"
    assert os.getenv("BDNEWS_TEST_OVERRIDE") == "from_process"


def test_database_execute_and_transaction_sqlite(tmp_path: Path) -> None:
    from bdnews.db import Database

    db = Database(db_path=tmp_path / "sample.db")
    try:
        db.run_ddl(["CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL);"])
        db.execute("INSERT INTO items (id, name) VALUES (?, ?)", (1, "alpha"))
        row = db.execute("SELECT id, name FROM items WHERE id = ?", (1,)).fetchone()
        assert row is not None and row["name"] == "alpha"

        with db.transaction() as tx:
            tx.execute("INSERT INTO items (id, name) VALUES (?, ?)", (2, "beta"))

        rows = db.execute("SELECT id, name FROM items ORDER BY id ASC").fetchall()
        assert [r["name"] for r in rows] == ["alpha", "beta"]
        assert db.ping() is True
    finally:
        db.close()


def test_database_postgres_execute_retries_once_on_operational_error(monkeypatch) -> None:
    from contextlib import contextmanager

    import psycopg

    from bdnews.db import Database

    calls = {"count": 0, "closed": 0}

    class FakeCur:
        rowcount = 1
        description = [("ok",)]

        def fetchall(self):
            return [{"ok": 1}]

    class FakeConn:
        def execute(self, sql, params=None):
            calls["count"] += 1
            if calls["count"] == 1:
                raise psycopg.OperationalError("connection closed")
            return FakeCur()

        def close(self):
            calls["closed"] += 1

    class FakePool:
        def __init__(self, *args, **kwargs) -> None:
            pass

        @contextmanager
        def connection(self):
            yield FakeConn()

        def close(self):
            pass

    monkeypatch.setattr("bdnews.db.ConnectionPool", FakePool)
    db = Database(database_url="postgresql://u:p@ep-test-pooler.aws.neon.tech/neondb")
    try:
        cur = db.execute("SELECT 1 AS ok")
        assert cur.fetchone() == {"ok": 1}
        assert calls["count"] == 2
        assert calls["closed"] == 1
    finally:
        db.close()


def test_to_iso_utc_and_from_iso_utc() -> None:
    naive = datetime(2026, 12, 5, 14, 30, 0)
    assert to_iso_utc(naive) == "2026-12-05T14:30:00Z"

    dhaka = timezone(timedelta(hours=6))
    aware_dhaka = datetime(2026, 12, 5, 20, 30, 0, tzinfo=dhaka)
    assert to_iso_utc(aware_dhaka) == "2026-12-05T14:30:00Z"

    assert from_iso_utc("2026-12-05T14:30:00Z") == datetime(2026, 12, 5, 14, 30, 0, tzinfo=UTC)
    assert from_iso_utc("2026-12-05T20:30:00+06:00") == datetime(
        2026, 12, 5, 14, 30, 0, tzinfo=UTC
    )
    assert from_iso_utc("2026-12-05T14:30:00") == datetime(2026, 12, 5, 14, 30, 0, tzinfo=UTC)


def test_resolve_store_target_and_sqlite_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://env:pass@ep-env-pooler/db")
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://env:pass@ep-env/db")

    assert resolve_store_target(Path("data/news.db")) == (Path("data/news.db"), None, None)
    assert resolve_store_target("data/news.db") == (Path("data/news.db"), None, None)

    assert resolve_store_target("postgresql://u:p@ep-pooler/db") == (
        None,
        "postgresql://u:p@ep-pooler/db",
        "postgresql://u:p@ep-pooler/db",
    )
    assert resolve_store_target(
        "  postgres://u:p@ep-pooler/db  ",
        unpooled_url="  postgresql://u:p@ep-direct/db  ",
    ) == (
        None,
        "postgres://u:p@ep-pooler/db",
        "postgresql://u:p@ep-direct/db",
    )
    assert resolve_store_target(
        Path("data/news.db"),
        database_url="postgresql://u:p@ep-pooler/db",
    ) == (
        Path("data/news.db"),
        "postgresql://u:p@ep-pooler/db",
        "postgresql://u:p@ep-pooler/db",
    )


def test_json_array_contains_expr_for_both_dialects(tmp_path: Path, monkeypatch) -> None:
    assert (
        json_array_contains_expr("a.themes_json", "sqlite")
        == "EXISTS (SELECT 1 FROM json_each(a.themes_json) WHERE value = ?)"
    )
    assert (
        json_array_contains_expr("g.bcs_papers_json", "postgres")
        == "EXISTS (SELECT 1 FROM jsonb_array_elements_text(g.bcs_papers_json::jsonb) "
        "AS elem WHERE elem = ?)"
    )

    sqlite_db = Database(db_path=tmp_path / "arr.db")
    try:
        assert sqlite_db.json_array_contains_expr("a.themes_json") == (
            "EXISTS (SELECT 1 FROM json_each(a.themes_json) WHERE value = ?)"
        )
    finally:
        sqlite_db.close()

    driver = FakePgDriver()
    driver.install(monkeypatch)
    pg_db = Database("postgresql://u:p@ep-pooler.aws.neon.tech/db")
    try:
        assert pg_db.json_array_contains_expr("a.themes_json") == (
            "EXISTS (SELECT 1 FROM jsonb_array_elements_text(a.themes_json::jsonb) "
            "AS elem WHERE elem = ?)"
        )
    finally:
        pg_db.close()


def test_database_pooled_vs_unpooled_ddl_routing_and_transaction_retry(monkeypatch) -> None:
    from contextlib import contextmanager

    driver = FakePgDriver()
    driver.install(monkeypatch)

    pooled_uri = "postgresql://u:p@ep-demo-pooler.aws.neon.tech/neondb?sslmode=require"
    direct_uri = "postgresql://u:p@ep-demo.aws.neon.tech/neondb?sslmode=require"

    db = Database(database_url=pooled_uri, unpooled_url=direct_uri)
    try:
        assert len(driver.pool_calls) == 1
        conninfo, pool_kwargs = driver.pool_calls[0]
        assert conninfo == pooled_uri
        assert pool_kwargs["kwargs"]["autocommit"] is True
        assert pool_kwargs["kwargs"]["prepare_threshold"] is None

        db.run_ddl(["CREATE TABLE demo (id TEXT PRIMARY KEY);"])
        assert len(driver.connect_calls) == 1
        ddl_uri, ddl_kwargs = driver.connect_calls[0]
        assert ddl_uri == direct_uri
        assert "-pooler" not in ddl_uri
        assert ddl_kwargs["autocommit"] is True
        assert ddl_kwargs["connect_timeout"] == 15
    finally:
        db.close()

    # Now verify Database.transaction() retries once on pre-yield OperationalError.
    attempts = {"tx": 0, "closed": 0}

    class RetryConn:
        @contextmanager
        def transaction(self):
            attempts["tx"] += 1
            if attempts["tx"] == 1:
                raise psycopg.OperationalError("transient drop")
            yield self

        def execute(self, sql, params=None):
            class _Cur:
                rowcount = 1

                def fetchone(self):
                    return {"id": "1"}

                def fetchall(self):
                    return [{"id": "1"}]

            return _Cur()

        def close(self):
            attempts["closed"] += 1

    class RetryPool:
        def __init__(self, *args, **kwargs) -> None:
            pass

        @contextmanager
        def connection(self):
            yield RetryConn()

        def close(self):
            pass

    monkeypatch.setattr("bdnews.db.ConnectionPool", RetryPool)
    retry_db = Database(database_url=pooled_uri)
    try:
        with retry_db.transaction() as tx:
            row = tx.execute("SELECT id FROM demo WHERE id = ?", ("1",)).fetchone()
            assert row == {"id": "1"}
        assert attempts["tx"] == 2
        assert attempts["closed"] == 1
    finally:
        retry_db.close()


def test_verify_postgres_schema_deduplicates_and_uses_unpooled(monkeypatch) -> None:
    driver = FakePgDriver(tuple_counts=True)
    driver.install(monkeypatch)
    driver.tables["articles"] = {("a1",): {"id": "a1"}}
    driver.tables["model_cooldowns"] = {("m1",): {"model": "m1"}, ("m2",): {"model": "m2"}}

    specs = (
        TableSpec(name="articles", columns=("id",), conflict_cols=("id",)),
        TableSpec(name="model_cooldowns", columns=("model",), conflict_cols=("model",)),
        TableSpec(name="editorial_articles", columns=("id",), conflict_cols=("id",)),
        TableSpec(name="model_cooldowns", columns=("model",), conflict_cols=("model",)),
    )
    unpooled = "postgresql://u:p@ep-direct.aws.neon.tech/neondb"
    counts = verify_postgres_schema(unpooled, specs)

    assert counts == [("articles", 1), ("model_cooldowns", 2), ("editorial_articles", 0)]
    assert [uri for uri, _ in driver.connect_calls] == [unpooled]

    with pytest.raises(ValueError, match="PostgreSQL"):
        verify_postgres_schema("sqlite:///local.db", specs)


def test_copy_sqlite_table_handles_bytes_conflicts_missing_and_tuples(tmp_path: Path) -> None:
    driver = FakePgDriver()
    pg_conn = driver.connect("postgresql://u:p@ep-direct.aws.neon.tech/neondb")

    src_db = tmp_path / "src.db"
    src = sqlite3.connect(src_db)
    src.execute("CREATE TABLE embeddings (article_id TEXT, model TEXT, dims INT, vector BLOB)")
    src.execute("INSERT INTO embeddings VALUES ('a1', 'emb-1', 2, ?)", (b"\x01\x02\x03\x04",))
    src.commit()

    emb_spec = TableSpec(
        name="embeddings",
        columns=("article_id", "model", "dims", "vector"),
        conflict_cols=("article_id", "model"),
        byte_cols=frozenset({"vector"}),
    )
    missing_spec = TableSpec(
        name="source_runs",
        columns=("run_id", "source_id"),
        conflict_cols=("run_id", "source_id"),
    )

    try:
        # Works with tuple rows (default sqlite3 row_factory=None) and converts byte_cols to bytes.
        inserted, total = copy_sqlite_table(src, pg_conn, emb_spec)
        assert (inserted, total) == (1, 1)
        sql, batch = driver.executemany_calls[0]
        assert "ON CONFLICT (article_id, model) DO NOTHING" in sql
        assert isinstance(batch[0][3], bytes)
        assert batch[0][3] == b"\x01\x02\x03\x04"

        # Re-running same import skips conflict cleanly.
        assert copy_sqlite_table(src, pg_conn, emb_spec) == (0, 1)

        # Missing table in older SQLite DB returns (0, current_pg_count) without error.
        assert copy_sqlite_table(src, pg_conn, missing_spec) == (0, 0)
    finally:
        src.close()


def test_import_sqlite_to_postgres_merges_legacy_cooldowns_and_deduplicates_summary(
    tmp_path: Path, monkeypatch
) -> None:
    from bdnews.editorials.storage import EDITORIAL_TABLE_SPECS
    from bdnews.storage import NEWS_TABLE_SPECS

    news_db = tmp_path / "news.db"
    ed_db = tmp_path / "editorials.db"

    n_conn = sqlite3.connect(news_db)
    n_conn.executescript(
        """
        CREATE TABLE articles (
            id TEXT PRIMARY KEY, source_id TEXT, org_group TEXT, language TEXT,
            url TEXT, title TEXT, snippet TEXT, section TEXT, homepage_rank INTEGER,
            published_at TEXT, fetched_at TEXT, last_seen_at TEXT
        );
        CREATE TABLE embeddings (
            article_id TEXT, model TEXT, dims INTEGER, vector BLOB, created_at TEXT
        );
        CREATE TABLE model_cooldowns (
            model TEXT PRIMARY KEY, cooldown_until TEXT, reason TEXT, updated_at TEXT
        );
        INSERT INTO articles VALUES (
            'a1', 's1', 'g1', 'en', 'https://ex/1', 'T', '', NULL, 1,
            '2026-12-05T00:00:00Z', '2026-12-05T00:00:00Z', '2026-12-05T00:00:00Z'
        );
        INSERT INTO embeddings VALUES ('a1', 'emb', 2, X'00010203', '2026-12-05T00:00:00Z');
        INSERT INTO model_cooldowns VALUES (
            'gemini-4-neon', '2026-12-05T02:00:00Z', 'rate_limit_minute', '2026-12-05T01:00:00Z'
        );
        """
    )
    n_conn.commit()
    n_conn.close()

    # Legacy editorials DB with editorial_model_cooldowns holding a later deadline.
    e_conn = sqlite3.connect(ed_db)
    e_conn.executescript(
        """
        CREATE TABLE editorial_articles (
            id TEXT PRIMARY KEY, source_id TEXT, source_name TEXT, scope TEXT,
            language TEXT, url TEXT, title TEXT, author TEXT, published_at TEXT,
            fetched_at TEXT, word_count INTEGER, reading_time_min INTEGER,
            summary TEXT, paragraphs_json TEXT, themes_json TEXT,
            is_manual INTEGER, is_read INTEGER, is_bookmarked INTEGER
        );
        CREATE TABLE editorial_model_cooldowns (
            model TEXT PRIMARY KEY, cooldown_until TEXT, reason TEXT, updated_at TEXT
        );
        INSERT INTO editorial_articles VALUES (
            'ed1', 'ds', 'Daily Star', 'bangladesh', 'en', 'https://ex/ed1', 'Ed',
            NULL, '2026-12-05T00:00:00Z', '2026-12-05T00:00:00Z', 100, 1,
            'Summary', '["Para 1"]', '["economy_ldc"]', 0, 0, 0
        );
        INSERT INTO editorial_model_cooldowns VALUES (
            'gemini-4-neon', '2026-12-05T08:00:00Z', 'quota_daily_or_zero', '2026-12-05T03:00:00Z'
        );
        INSERT INTO editorial_model_cooldowns VALUES (
            'gemma-4-31b-it', '2026-12-05T04:00:00Z', 'empty_batch', '2026-12-05T02:00:00Z'
        );
        """
    )
    e_conn.commit()
    e_conn.close()

    driver = FakePgDriver()
    driver.install(monkeypatch)
    unpooled = "postgresql://u:p@ep-direct.aws.neon.tech/neondb"
    summary = import_sqlite_to_postgres(
        unpooled,
        [(news_db, NEWS_TABLE_SPECS), (ed_db, EDITORIAL_TABLE_SPECS)],
    )

    assert [uri for uri, _ in driver.connect_calls] == [unpooled]
    assert driver.commits == 1
    assert len(summary) == 11
    assert [name for name, _, _ in summary] == [
        "articles",
        "embeddings",
        "cluster_analyses",
        "model_cooldowns",
        "source_runs",
        "user_profiles",
        "editorial_articles",
        "editorial_grades",
        "editorial_annotations",
        "editorial_study_state",
        "editorial_runs",
    ]
    by_table = {name: (ins, total) for name, ins, total in summary}
    assert by_table["articles"] == (1, 1)
    assert by_table["embeddings"] == (1, 1)
    assert by_table["editorial_articles"] == (1, 1)
    assert by_table["model_cooldowns"] == (2, 2)

    cooldown_rows = driver.tables["model_cooldowns"]
    assert cooldown_rows[("gemini-4-neon",)]["cooldown_until"] == "2026-12-05T08:00:00Z"
    assert cooldown_rows[("gemini-4-neon",)]["reason"] == "quota_daily_or_zero"
    assert cooldown_rows[("gemma-4-31b-it",)]["reason"] == "empty_batch"

    cooldown_sqls = [sql for sql, _ in driver.executemany_calls if "INTO model_cooldowns" in sql]
    assert len(cooldown_sqls) == 2
    assert all(MODEL_COOLDOWN_CONFLICT_UPDATE in sql for sql in cooldown_sqls)
