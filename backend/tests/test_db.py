"""Tests for Neon Postgres / SQLite database utilities and SQL translation."""

from __future__ import annotations

from pathlib import Path

from bdnews.db import (
    is_postgres_url,
    load_project_env,
    resolve_database_urls,
    translate_qmark_to_pyformat,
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
