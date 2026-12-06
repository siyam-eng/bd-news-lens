"""Tests for EditorialStore persistence, annotations bounds, cascade, and Markdown export."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fake_pg import FakePgDriver

from bdnews.db import MODEL_COOLDOWN_CONFLICT_UPDATE
from bdnews.editorials.config import load_editorials_config
from bdnews.editorials.exporter import render_notebook_markdown
from bdnews.editorials.models import CreateAnnotationRequest, PatchAnnotationRequest
from bdnews.editorials.storage import (
    _SCHEMA_STATEMENTS,
    EDITORIAL_TABLE_SPECS,
    EditorialStore,
)
from bdnews.storage import NewsStore

REPO_ROOT = Path(__file__).resolve().parents[2]
EDITORIALS_YAML = REPO_ROOT / "config" / "editorials.yaml"


def test_scraped_article_non_overwrite_and_filters(tmp_path: Path) -> None:
    now = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
    with EditorialStore(tmp_path / "editorials.db") as store:
        aid, inserted = store.insert_scraped_article(
            article_id="art1",
            source_id="daily_star_editorial",
            source_name="The Daily Star Editorial",
            scope="bangladesh",
            language="en",
            url="https://www.thedailystar.net/opinion/editorial/news/test-1",
            title="LDC Graduation Challenges",
            author="Editorial Board",
            published_at=now,
            fetched_at=now,
            word_count=240,
            reading_time_min=2,
            summary="Bangladesh prepares for LDC graduation in 2026.",
            paragraphs=["Paragraph zero on LDC graduation.", "Paragraph one on export diversity."],
            themes=["economy_ldc"],
        )
        assert aid == "art1"
        assert inserted is True

        # Re-inserting same URL must NOT overwrite paragraphs_json.
        aid2, inserted2 = store.insert_scraped_article(
            article_id="art1_dup",
            source_id="daily_star_editorial",
            source_name="The Daily Star Editorial",
            scope="bangladesh",
            language="en",
            url="https://www.thedailystar.net/opinion/editorial/news/test-1",
            title="Changed Title",
            author=None,
            published_at=now,
            fetched_at=now,
            word_count=10,
            reading_time_min=1,
            summary="Changed",
            paragraphs=["Overwritten paragraph"],
            themes=["geopolitics_ir"],
        )
        assert aid2 == "art1"
        assert inserted2 is False

        detail = store.get_article("art1")
        assert detail is not None
        assert detail.paragraphs == [
            "Paragraph zero on LDC graduation.",
            "Paragraph one on export diversity.",
        ]

        total, items = store.list_articles(scope="bangladesh", theme="economy_ldc", q="LDC")
        assert total == 1
        assert items[0].id == "art1"


def test_annotations_bounds_explicit_null_theme_cascade_and_export(tmp_path: Path) -> None:
    now = datetime(2026, 12, 4, 4, 0, tzinfo=UTC)
    cfg = load_editorials_config(EDITORIALS_YAML)

    with EditorialStore(tmp_path / "editorials.db") as store:
        manual = store.insert_manual_article(
            source_name="CPD Policy Brief",
            scope="bangladesh",
            language="en",
            title="Fiscal Space and Tax-GDP Ratio",
            author="Dr. Fahmida",
            url="https://example.org/cpd-fiscal",
            published_at=now,
            fetched_at=now,
            word_count=200,
            reading_time_min=1,
            summary="Tax-to-GDP ratio remains below 8 percent.",
            paragraphs=[
                "Bangladesh's tax-to-GDP ratio remains under 8 percent, limiting social spending.",
                "Institutional reform of the National Board of Revenue is urgent.",
            ],
            themes=["economy_ldc", "governance_democracy"],
        )

        # Missing article -> KeyError
        with pytest.raises(KeyError):
            store.create_annotation(
                CreateAnnotationRequest(
                    article_id="missing_id",
                    paragraph_index=0,
                    start_offset=0,
                    end_offset=5,
                    quote_text="Hello",
                    note_type="note",
                )
            )

        # Out-of-bounds paragraph_index or offsets -> ValueError
        with pytest.raises(ValueError):
            store.create_annotation(
                CreateAnnotationRequest(
                    article_id=manual.id,
                    paragraph_index=5,
                    start_offset=0,
                    end_offset=5,
                    quote_text="Hello",
                    note_type="data_stat",
                )
            )
        with pytest.raises(ValueError):
            store.create_annotation(
                CreateAnnotationRequest(
                    article_id=manual.id,
                    paragraph_index=0,
                    start_offset=10,
                    end_offset=999,
                    quote_text="Too long",
                    note_type="data_stat",
                )
            )

        ann1 = store.create_annotation(
            CreateAnnotationRequest(
                article_id=manual.id,
                paragraph_index=0,
                start_offset=0,
                end_offset=49,
                quote_text="Bangladesh's tax-to-GDP ratio remains under 8 per",
                note_type="data_stat",
                theme_id="economy_ldc",
                note_body="Key macro stat for BCS economy essay.",
            ),
            now_utc=now,
        )
        ann2 = store.create_annotation(
            CreateAnnotationRequest(
                article_id=manual.id,
                paragraph_index=1,
                start_offset=0,
                end_offset=20,
                quote_text="Institutional reform",
                note_type="policy_concept",
                theme_id="governance_democracy",
                note_body="Governance angle.",
            ),
            now_utc=now,
        )

        # Omitted theme_id preserves existing theme_id.
        upd_body = store.update_annotation(
            ann2.id,
            PatchAnnotationRequest(note_body="Updated governance note."),
            now_utc=now,
        )
        assert upd_body is not None
        assert upd_body.theme_id == "governance_democracy"
        assert upd_body.note_body == "Updated governance note."

        # Explicit theme_id=None clears theme_id via model_fields_set.
        cleared = store.update_annotation(
            ann2.id,
            PatchAnnotationRequest(theme_id=None),
            now_utc=now,
        )
        assert cleared is not None
        assert cleared.theme_id is None

        notebook_items = store.list_annotations()
        assert len(notebook_items) == 2

        md = render_notebook_markdown(notebook_items, cfg.themes_by_id)
        assert md.startswith("# BCS Essay Notebook\n")
        assert "## Economy, LDC & Development" in md
        assert "### Data & Statistics" in md
        assert "## Untagged / General" in md
        assert md.index("## Economy, LDC & Development") < md.index("## Untagged / General")
        assert '["Fiscal Space and Tax-GDP Ratio"](https://example.org/cpd-fiscal)' in md
        assert f"({now.strftime('%Y-%m-%d')})" in md

        # Cascade delete removes child annotations when parent article is deleted.
        assert store.delete_article(manual.id) is True
        assert store.list_annotations() == []
        assert ann1.id not in [a.id for a in store.list_annotations()]


def test_unified_model_cooldowns_crud_and_no_legacy_table(tmp_path: Path) -> None:
    db_path = tmp_path / "editorials.db"
    now = datetime(2026, 12, 5, 4, 0, tzinfo=UTC)

    with EditorialStore(db_path) as store:
        assert store.get_active_cooldowns(now_utc=now) == {}
        assert store.is_model_in_cooldown("gemini-4-neon", now_utc=now) is False

        store.set_model_cooldown(
            "gemini-4-neon",
            now + timedelta(minutes=10),
            "rate_limit_minute",
            now,
        )
        store.set_model_cooldown(
            "expired-model",
            now - timedelta(minutes=1),
            "api_error",
            now,
        )

        assert store.is_model_in_cooldown("gemini-4-neon", now_utc=now) is True
        assert store.is_model_in_cooldown("expired-model", now_utc=now) is False
        assert store.get_active_model_cooldowns(now_utc=now) == {"gemini-4-neon"}

        active = store.get_active_cooldowns(now_utc=now)
        assert list(active.keys()) == ["gemini-4-neon"]
        assert active["gemini-4-neon"] == (now + timedelta(minutes=10), "rate_limit_minute")

        removed = store.clear_expired_cooldowns(now_utc=now)
        assert removed == 1

    conn = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert "model_cooldowns" in tables
        assert "editorial_model_cooldowns" not in tables
    finally:
        conn.close()


def test_legacy_editorial_model_cooldowns_migrated_and_dropped(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_editorials.db"
    now = datetime(2026, 12, 5, 5, 0, tzinfo=UTC)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE editorial_model_cooldowns (
                model TEXT PRIMARY KEY,
                cooldown_until TEXT NOT NULL,
                reason TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE model_cooldowns (
                model TEXT PRIMARY KEY,
                cooldown_until TEXT NOT NULL,
                reason TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        # Legacy table has a later cooldown for gemini-4-neon and a legacy-only entry.
        conn.execute(
            "INSERT INTO model_cooldowns VALUES (?, ?, ?, ?)",
            ("gemini-4-neon", "2026-12-05T05:10:00Z", "rate_limit_minute", "2026-12-05T05:00:00Z"),
        )
        conn.execute(
            "INSERT INTO editorial_model_cooldowns VALUES (?, ?, ?, ?)",
            (
                "gemini-4-neon",
                "2026-12-05T06:00:00Z",
                "quota_daily_or_zero",
                "2026-12-05T05:01:00Z",
            ),
        )
        conn.execute(
            "INSERT INTO editorial_model_cooldowns VALUES (?, ?, ?, ?)",
            ("gemma-4-31b-it", "2026-12-05T05:20:00Z", "empty_batch", "2026-12-05T05:00:00Z"),
        )
        conn.commit()
    finally:
        conn.close()

    with EditorialStore(db_path) as store:
        active = store.get_active_cooldowns(now_utc=now)
        assert active["gemini-4-neon"] == (
            datetime(2026, 12, 5, 6, 0, tzinfo=UTC),
            "quota_daily_or_zero",
        )
        assert active["gemma-4-31b-it"] == (
            datetime(2026, 12, 5, 5, 20, tzinfo=UTC),
            "empty_batch",
        )

    verify_conn = sqlite3.connect(db_path)
    try:
        legacy = verify_conn.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'editorial_model_cooldowns'"
        ).fetchone()
        assert legacy is None
    finally:
        verify_conn.close()


def test_stores_preserve_database_url_none_sqlite_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://invalid-host:5432/bdnews")
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://invalid-host:5432/bdnews")

    now = datetime(2026, 12, 5, 6, 0, tzinfo=UTC)
    with NewsStore(tmp_path / "news.db") as news_store, EditorialStore(
        tmp_path / "editorials.db"
    ) as ed_store:
        assert news_store.backend == "sqlite"
        assert ed_store.backend == "sqlite"
        news_store.set_model_cooldown(
            "gemini-4-neon", now + timedelta(minutes=5), "rate_limit_minute", now
        )
        assert news_store.is_model_in_cooldown("gemini-4-neon", now_utc=now) is True
        assert ed_store.is_model_in_cooldown("gemini-4-neon", now_utc=now) is False


def test_editorial_table_specs_match_ddl() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        for stmt in _SCHEMA_STATEMENTS:
            conn.execute(stmt)
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert tables == {spec.name for spec in EDITORIAL_TABLE_SPECS}

        for spec in EDITORIAL_TABLE_SPECS:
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

    by_name = {spec.name: spec for spec in EDITORIAL_TABLE_SPECS}
    cooldown_spec = by_name["model_cooldowns"]
    assert cooldown_spec.legacy_source_tables == ("editorial_model_cooldowns",)
    assert cooldown_spec.on_conflict_update == MODEL_COOLDOWN_CONFLICT_UPDATE


def _sample_pg_detail_row(
    *,
    is_read: int = 0,
    themes_json: str = '["economy_ldc"]',
    title: str = "LDC Transition",
) -> dict[str, object]:
    return {
        "id": "ed1",
        "source_id": "daily_star_editorial",
        "source_name": "The Daily Star Editorial",
        "scope": "bangladesh",
        "language": "en",
        "url": "https://www.thedailystar.net/opinion/editorial/news/ldc",
        "title": title,
        "author": "Editorial Board",
        "published_at": "2026-12-05T00:00:00Z",
        "fetched_at": "2026-12-05T01:00:00Z",
        "word_count": 440,
        "reading_time_min": 2,
        "summary": "Summary of LDC transition.",
        "paragraphs_json": '["Paragraph zero.", "Paragraph one."]',
        "themes_json": themes_json,
        "is_manual": 0,
        "is_read": is_read,
        "is_bookmarked": 1,
        "grade_total_score": 88,
        "grade_priority_tier": "must_read",
        "grade_relevance_score": 26,
        "grade_bd_relevance": 90,
        "grade_global_influence": 72,
        "grade_analytical_depth_score": 25,
        "grade_author_authority_score": 14,
        "grade_essay_craft_score": 18,
        "grade_author_type": "editorial_board",
        "grade_author_bio": None,
        "grade_analytical_mode": "data_policy",
        "grade_bcs_papers_json": '["essay", "bd_affairs"]',
        "grade_verdict": "High-value policy analysis.",
        "grade_grading_source": "llm",
        "grade_grading_model": "gemini-4-neon",
        "grade_graded_at": "2026-12-05T01:05:00Z",
        "annotations_json": [
            {
                "id": "ann1",
                "article_id": "ed1",
                "paragraph_index": 0,
                "start_offset": 0,
                "end_offset": 9,
                "quote_text": "Paragraph",
                "note_type": "policy_concept",
                "theme_id": "economy_ldc",
                "note_body": "Key point",
                "created_at": "2026-12-05T02:00:00Z",
                "updated_at": "2026-12-05T02:00:00Z",
            }
        ],
    }


def test_editorial_store_postgres_list_get_and_cte_update_contracts(monkeypatch) -> None:
    driver = FakePgDriver()
    driver.install(monkeypatch)

    list_row = _sample_pg_detail_row()
    list_row["total_cnt"] = 1
    list_row["annotation_count"] = 1
    driver.add_handler(lambda sql, _p: "COUNT(*) OVER() AS total_cnt" in sql, [list_row])
    driver.add_handler(lambda sql, _p: "SELECT COUNT(*) AS cnt" in sql, [{"cnt": 5}])
    driver.add_handler(
        lambda sql, _p: "WITH updated AS" in sql,
        [_sample_pg_detail_row(is_read=1, themes_json='["governance_democracy"]', title="Edited")],
    )
    driver.add_handler(
        lambda sql, _p: "WITH target AS" in sql,
        [_sample_pg_detail_row(is_read=1)],
    )
    driver.add_handler(
        lambda sql, _p: (
            "AS annotations_json" in sql
            and "WITH updated AS" not in sql
            and "WITH target AS" not in sql
        ),
        [_sample_pg_detail_row()],
    )

    pooled = "postgresql://u:p@ep-demo-pooler.aws.neon.tech/neondb"
    unpooled = "postgresql://u:p@ep-demo.aws.neon.tech/neondb"

    with EditorialStore(pooled, unpooled_url=unpooled) as store:
        assert store.backend == "postgres"
        assert [uri for uri, _ in driver.connect_calls] == [unpooled]
        assert driver.pool_calls[0][0] == pooled

        driver.executed.clear()
        total, summaries = store.list_articles(
            theme="economy_ldc",
            bcs_paper="essay",
            limit=20,
            offset=0,
        )
        assert total == 1
        assert len(summaries) == 1
        assert summaries[0].id == "ed1"
        assert summaries[0].grade is not None
        assert summaries[0].grade.bcs_papers == ["essay", "bd_affairs"]

        list_sql, list_params = driver.executed[-1]
        assert "jsonb_array_elements_text(a.themes_json::jsonb)" in list_sql
        assert "jsonb_array_elements_text(g.bcs_papers_json::jsonb)" in list_sql
        assert "COUNT(*) OVER() AS total_cnt" in list_sql
        assert list_sql.count("%s") == 4
        assert "?" not in list_sql
        assert list_params == ("economy_ldc", "essay", 20, 0)

        # Verify offset > 0 empty-page fallback still executes COUNT(*) AS cnt.
        driver2 = FakePgDriver()
        driver2.install(monkeypatch)
        driver2.add_handler(lambda sql, _p: "SELECT COUNT(*) AS cnt" in sql, [{"cnt": 5}])
        with EditorialStore(pooled, unpooled_url=unpooled) as empty_page_store:
            fallback_total, fallback_items = empty_page_store.list_articles(
                theme="economy_ldc",
                limit=20,
                offset=10,
            )
            assert fallback_total == 5
            assert fallback_items == []
            assert "SELECT COUNT(*) AS cnt" in driver2.executed[-1][0]

        # Reinstall primary driver for detail & CTE update assertions.
        driver.install(monkeypatch)

        # Detail reads (get_article & get_article_by_url) for a Member emit 1-RTT json_agg queries.
        driver.executed.clear()
        detail_id = store.get_article("ed1", user_id="user_1")
        assert detail_id is not None
        assert detail_id.annotation_count == 1
        assert detail_id.annotations[0].quote_text == "Paragraph"
        get_sql, get_params = driver.executed[-1]
        assert "json_agg(" in get_sql
        assert "n.user_id = %s" in get_sql
        assert "WHERE a.id = %s" in get_sql
        assert get_params == ("user_1", "user_1", "ed1", "user_1")

        detail_url = store.get_article_by_url(
            "https://www.thedailystar.net/opinion/editorial/news/ldc",
            user_id="user_1",
        )
        assert detail_url is not None and detail_url.id == "ed1"
        url_sql, url_params = driver.executed[-1]
        assert "json_agg(" in url_sql
        assert "WHERE a.url = %s" in url_sql
        assert url_params == (
            "user_1",
            "user_1",
            "https://www.thedailystar.net/opinion/editorial/news/ldc",
        )

        # Metadata-only update_article uses 1-RTT CTE UPDATE ... RETURNING *.
        driver.executed.clear()
        updated = store.update_article(
            "ed1",
            user_id="user_1",
            themes=["governance_democracy"],
            title="Edited",
        )
        assert updated is not None
        assert updated.themes == ["governance_democracy"]
        assert updated.title == "Edited"
        assert len(driver.executed) == 1
        cte_sql, cte_params = driver.executed[0]
        assert "WITH updated AS" in cte_sql
        assert "RETURNING *" in cte_sql
        assert "json_agg(" in cte_sql
        assert cte_params == ('["governance_democracy"]', "Edited", "ed1", "user_1", "user_1")

        # Study-state toggle (is_read) uses 1-RTT CTE upsert on editorial_study_state.
        driver.executed.clear()
        read_updated = store.set_study_state(
            user_id="user_1",
            article_id="ed1",
            is_read=True,
        )
        assert read_updated is not None
        assert read_updated.is_read is True
        assert len(driver.executed) == 1
        study_sql, _ = driver.executed[0]
        assert "INSERT INTO editorial_study_state" in study_sql
        assert "json_agg(" in study_sql
