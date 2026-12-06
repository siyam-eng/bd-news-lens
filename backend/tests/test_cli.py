"""Contract tests for bdnews db CLI commands (migrate & import-sqlite)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fake_pg import FakePgDriver
from typer.testing import CliRunner

from bdnews.cli import app as cli_app


def test_cli_db_migrate_delegates_to_verify_postgres_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    driver = FakePgDriver(tuple_counts=True)
    driver.install(monkeypatch)
    driver.tables["articles"] = {("a1",): {"id": "a1"}}
    driver.tables["editorial_articles"] = {("e1",): {"id": "e1"}, ("e2",): {"id": "e2"}}

    pooled = "postgresql://u:p@ep-demo-pooler.aws.neon.tech/neondb"
    unpooled = "postgresql://u:p@ep-demo.aws.neon.tech/neondb"
    monkeypatch.setenv("DATABASE_URL", pooled)
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", unpooled)
    monkeypatch.setattr("bdnews.cli.load_project_env", lambda *args, **kwargs: None)

    runner = CliRunner()
    res = runner.invoke(cli_app, ["db", "migrate"])
    assert res.exit_code == 0, res.output
    assert "Neon Postgres schema verified" in res.output
    assert "articles" in res.output
    assert "editorial_articles" in res.output
    assert "model_cooldowns" in res.output

    # Every direct psycopg.connect (2x run_ddl + verify_postgres_schema) uses unpooled_url.
    assert len(driver.connect_calls) == 3
    assert all(uri == unpooled for uri, _ in driver.connect_calls)
    assert all("-pooler" not in uri for uri, _ in driver.connect_calls)


def test_cli_db_import_sqlite_delegates_to_import_sqlite_to_postgres(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
        INSERT INTO articles VALUES (
            'a1', 's1', 'g1', 'en', 'https://ex/1', 'T', '', NULL, 1,
            '2026-12-05T00:00:00Z', '2026-12-05T00:00:00Z', '2026-12-05T00:00:00Z'
        );
        INSERT INTO embeddings VALUES ('a1', 'emb', 2, X'01020304', '2026-12-05T00:00:00Z');
        """
    )
    n_conn.commit()
    n_conn.close()

    e_conn = sqlite3.connect(ed_db)
    e_conn.executescript(
        """
        CREATE TABLE editorial_model_cooldowns (
            model TEXT PRIMARY KEY, cooldown_until TEXT, reason TEXT, updated_at TEXT
        );
        INSERT INTO editorial_model_cooldowns VALUES (
            'gemini-4-neon', '2026-12-05T09:00:00Z', 'rate_limit_minute', '2026-12-05T01:00:00Z'
        );
        """
    )
    e_conn.commit()
    e_conn.close()

    driver = FakePgDriver()
    driver.install(monkeypatch)
    pooled = "postgresql://u:p@ep-demo-pooler.aws.neon.tech/neondb"
    unpooled = "postgresql://u:p@ep-demo.aws.neon.tech/neondb"
    monkeypatch.setenv("DATABASE_URL", pooled)
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", unpooled)
    monkeypatch.setattr("bdnews.cli.load_project_env", lambda *args, **kwargs: None)

    runner = CliRunner()
    res = runner.invoke(
        cli_app,
        [
            "db",
            "import-sqlite",
            "--news-db",
            str(news_db),
            "--editorials-db",
            str(ed_db),
        ],
    )
    assert res.exit_code == 0, res.output
    assert "SQLite -> Neon Postgres Import Summary" in res.output
    assert "articles" in res.output
    assert "embeddings" in res.output
    assert "model_cooldowns" in res.output
    assert len(driver.tables["articles"]) == 1
    assert len(driver.tables["embeddings"]) == 1
    assert driver.tables["model_cooldowns"][("gemini-4-neon",)]["reason"] == "rate_limit_minute"
    assert all(uri == unpooled for uri, _ in driver.connect_calls)
