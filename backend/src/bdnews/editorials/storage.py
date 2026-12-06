"""Database persistence layer for BCS Editorial Reader & Essay Annotation Studio."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from bdnews.config import Language
from bdnews.db import (
    MODEL_COOLDOWN_CONFLICT_UPDATE,
    Database,
    DbBackend,
    DbSession,
    TableSpec,
    from_iso_utc,
    json_array_contains_expr,
    resolve_store_target,
    to_iso_utc,
)
from bdnews.editorials.config import EditorialScope
from bdnews.editorials.extractor import strip_markdown_block
from bdnews.editorials.grader import grade_editorial_heuristic
from bdnews.editorials.models import (
    AdminUserSummary,
    AnalyticalMode,
    AuthorType,
    BcsPaperFit,
    CreateAnnotationRequest,
    EditorialAnnotation,
    EditorialArticleDetail,
    EditorialArticleSummary,
    EditorialGrade,
    EditorialSort,
    EditorialSourceRunRecord,
    NotebookAnnotationItem,
    PatchAnnotationRequest,
    PriorityTier,
    SyncVisitorResponse,
    UserProfile,
    UserRole,
    VisitorStudyStateSync,
)
from bdnews.models import SourceStatus

LEGACY_USER_ID = "__legacy__"

_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS user_profiles (
        user_id       TEXT PRIMARY KEY,
        email         TEXT NOT NULL UNIQUE,
        display_name  TEXT NOT NULL,
        bio           TEXT NOT NULL DEFAULT '',
        study_focus   TEXT NOT NULL DEFAULT '',
        role          TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('member', 'admin')),
        is_active     INTEGER NOT NULL DEFAULT 1,
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_user_profiles_role ON user_profiles(role, is_active)",
    "CREATE INDEX IF NOT EXISTS idx_user_profiles_created ON user_profiles(created_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS editorial_articles (
        id               TEXT PRIMARY KEY,
        source_id        TEXT NOT NULL,
        source_name      TEXT NOT NULL,
        scope            TEXT NOT NULL CHECK (scope IN ('bangladesh', 'international')),
        language         TEXT NOT NULL CHECK (language IN ('bn', 'en')),
        url              TEXT,
        title            TEXT NOT NULL,
        author           TEXT,
        published_at     TEXT NOT NULL,
        fetched_at       TEXT NOT NULL,
        word_count       INTEGER NOT NULL DEFAULT 0,
        reading_time_min INTEGER NOT NULL DEFAULT 1,
        summary          TEXT NOT NULL DEFAULT '',
        paragraphs_json  TEXT NOT NULL,
        themes_json      TEXT NOT NULL DEFAULT '[]',
        is_manual        INTEGER NOT NULL DEFAULT 0,
        is_read          INTEGER NOT NULL DEFAULT 0,
        is_bookmarked    INTEGER NOT NULL DEFAULT 0,
        owner_user_id    TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ed_articles_published ON editorial_articles(published_at DESC)",
    (
        "CREATE INDEX IF NOT EXISTS idx_ed_articles_scope "
        "ON editorial_articles(scope, published_at DESC)"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_ed_articles_source "
        "ON editorial_articles(source_id, published_at DESC)"
    ),
    """
    CREATE TABLE IF NOT EXISTS editorial_annotations (
        id              TEXT PRIMARY KEY,
        article_id      TEXT NOT NULL REFERENCES editorial_articles(id) ON DELETE CASCADE,
        paragraph_index INTEGER NOT NULL,
        start_offset    INTEGER NOT NULL,
        end_offset      INTEGER NOT NULL,
        quote_text      TEXT NOT NULL,
        note_type       TEXT NOT NULL CHECK (
            note_type IN ('data_stat', 'policy_concept', 'argument_quote', 'vocabulary', 'note')
        ),
        theme_id        TEXT,
        note_body       TEXT NOT NULL DEFAULT '',
        created_at      TEXT NOT NULL,
        updated_at      TEXT NOT NULL,
        user_id         TEXT NOT NULL DEFAULT '__legacy__'
    )
    """,
    (
        "CREATE INDEX IF NOT EXISTS idx_ed_ann_article "
        "ON editorial_annotations(article_id, paragraph_index, start_offset)"
    ),
    "CREATE INDEX IF NOT EXISTS idx_ed_ann_theme ON editorial_annotations(theme_id)",
    "CREATE INDEX IF NOT EXISTS idx_ed_ann_type ON editorial_annotations(note_type)",
    """
    CREATE TABLE IF NOT EXISTS editorial_study_state (
        user_id       TEXT NOT NULL,
        article_id    TEXT NOT NULL REFERENCES editorial_articles(id) ON DELETE CASCADE,
        is_read       INTEGER NOT NULL DEFAULT 0,
        is_bookmarked INTEGER NOT NULL DEFAULT 0,
        updated_at    TEXT NOT NULL,
        PRIMARY KEY (user_id, article_id)
    )
    """,
    (
        "CREATE INDEX IF NOT EXISTS idx_ed_study_bookmarked "
        "ON editorial_study_state(user_id, is_bookmarked)"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_ed_study_read "
        "ON editorial_study_state(user_id, is_read)"
    ),
    """
    CREATE TABLE IF NOT EXISTS editorial_runs (
        run_id          TEXT NOT NULL,
        source_id       TEXT NOT NULL,
        status          TEXT NOT NULL,
        articles_found  INTEGER NOT NULL DEFAULT 0,
        new_articles    INTEGER NOT NULL DEFAULT 0,
        latency_ms      INTEGER NOT NULL DEFAULT 0,
        error_message   TEXT,
        checked_at      TEXT NOT NULL,
        PRIMARY KEY (run_id, source_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ed_runs_source ON editorial_runs(source_id, checked_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS editorial_grades (
        article_id             TEXT PRIMARY KEY REFERENCES editorial_articles(id) ON DELETE CASCADE,
        total_score            INTEGER NOT NULL,
        priority_tier          TEXT NOT NULL,
        relevance_score        INTEGER NOT NULL,
        bd_relevance           INTEGER NOT NULL,
        global_influence       INTEGER NOT NULL,
        analytical_depth_score INTEGER NOT NULL,
        author_authority_score INTEGER NOT NULL,
        essay_craft_score      INTEGER NOT NULL,
        author_type            TEXT NOT NULL,
        author_bio             TEXT,
        analytical_mode        TEXT NOT NULL,
        bcs_papers_json        TEXT NOT NULL DEFAULT '[]',
        verdict                TEXT NOT NULL DEFAULT '',
        grading_source         TEXT NOT NULL DEFAULT 'heuristic',
        grading_model          TEXT,
        graded_at              TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_ed_grades_score ON editorial_grades(total_score DESC)",
    (
        "CREATE INDEX IF NOT EXISTS idx_ed_grades_tier "
        "ON editorial_grades(priority_tier, total_score DESC)"
    ),
    """
    CREATE TABLE IF NOT EXISTS model_cooldowns (
        model           TEXT PRIMARY KEY,
        cooldown_until  TEXT NOT NULL,
        reason          TEXT NOT NULL,
        updated_at      TEXT NOT NULL
    )
    """,
]

_PG_MIGRATION_STATEMENTS = [
    "ALTER TABLE editorial_articles ADD COLUMN IF NOT EXISTS owner_user_id TEXT",
    "ALTER TABLE editorial_articles DROP CONSTRAINT IF EXISTS editorial_articles_url_key",
    (
        "ALTER TABLE editorial_annotations ADD COLUMN IF NOT EXISTS "
        "user_id TEXT NOT NULL DEFAULT '__legacy__'"
    ),
]

_MULTIUSER_INDEX_STATEMENTS = [
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_ed_articles_shared_url "
        "ON editorial_articles(url) WHERE owner_user_id IS NULL AND url IS NOT NULL"
    ),
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_ed_articles_personal_url "
        "ON editorial_articles(owner_user_id, url) "
        "WHERE owner_user_id IS NOT NULL AND url IS NOT NULL"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_ed_articles_owner "
        "ON editorial_articles(owner_user_id, published_at DESC)"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_ed_ann_user_article "
        "ON editorial_annotations(user_id, article_id, paragraph_index, start_offset)"
    ),
]

EDITORIAL_TABLE_SPECS: tuple[TableSpec, ...] = (
    TableSpec(
        name="user_profiles",
        columns=(
            "user_id",
            "email",
            "display_name",
            "bio",
            "study_focus",
            "role",
            "is_active",
            "created_at",
            "updated_at",
        ),
        conflict_cols=("user_id",),
    ),
    TableSpec(
        name="editorial_articles",
        columns=(
            "id",
            "source_id",
            "source_name",
            "scope",
            "language",
            "url",
            "title",
            "author",
            "published_at",
            "fetched_at",
            "word_count",
            "reading_time_min",
            "summary",
            "paragraphs_json",
            "themes_json",
            "is_manual",
            "is_read",
            "is_bookmarked",
            "owner_user_id",
        ),
        conflict_cols=("id",),
    ),
    TableSpec(
        name="editorial_grades",
        columns=(
            "article_id",
            "total_score",
            "priority_tier",
            "relevance_score",
            "bd_relevance",
            "global_influence",
            "analytical_depth_score",
            "author_authority_score",
            "essay_craft_score",
            "author_type",
            "author_bio",
            "analytical_mode",
            "bcs_papers_json",
            "verdict",
            "grading_source",
            "grading_model",
            "graded_at",
        ),
        conflict_cols=("article_id",),
    ),
    TableSpec(
        name="editorial_annotations",
        columns=(
            "id",
            "article_id",
            "paragraph_index",
            "start_offset",
            "end_offset",
            "quote_text",
            "note_type",
            "theme_id",
            "note_body",
            "created_at",
            "updated_at",
            "user_id",
        ),
        conflict_cols=("id",),
    ),
    TableSpec(
        name="editorial_study_state",
        columns=("user_id", "article_id", "is_read", "is_bookmarked", "updated_at"),
        conflict_cols=("user_id", "article_id"),
    ),
    TableSpec(
        name="editorial_runs",
        columns=(
            "run_id",
            "source_id",
            "status",
            "articles_found",
            "new_articles",
            "latency_ms",
            "error_message",
            "checked_at",
        ),
        conflict_cols=("run_id", "source_id"),
    ),
    TableSpec(
        name="model_cooldowns",
        columns=("model", "cooldown_until", "reason", "updated_at"),
        conflict_cols=("model",),
        legacy_source_tables=("editorial_model_cooldowns",),
        on_conflict_update=MODEL_COOLDOWN_CONFLICT_UPDATE,
    ),
)

_ARTICLE_SUMMARY_BASE_COLS = """
    a.id, a.source_id, a.source_name, a.scope, a.language, a.url,
    a.title, a.author, a.published_at, a.fetched_at, a.word_count,
    a.reading_time_min, a.summary, a.themes_json, a.is_manual,
    a.owner_user_id
"""

_ARTICLE_DETAIL_BASE_COLS = """
    a.id, a.source_id, a.source_name, a.scope, a.language, a.url,
    a.title, a.author, a.published_at, a.fetched_at, a.word_count,
    a.reading_time_min, a.summary, a.paragraphs_json, a.themes_json,
    a.is_manual, a.owner_user_id
"""

_GRADE_SELECT_COLS = """
    g.total_score AS grade_total_score,
    g.priority_tier AS grade_priority_tier,
    g.relevance_score AS grade_relevance_score,
    g.bd_relevance AS grade_bd_relevance,
    g.global_influence AS grade_global_influence,
    g.analytical_depth_score AS grade_analytical_depth_score,
    g.author_authority_score AS grade_author_authority_score,
    g.essay_craft_score AS grade_essay_craft_score,
    g.author_type AS grade_author_type,
    g.author_bio AS grade_author_bio,
    g.analytical_mode AS grade_analytical_mode,
    g.bcs_papers_json AS grade_bcs_papers_json,
    g.verdict AS grade_verdict,
    g.grading_source AS grade_grading_source,
    g.grading_model AS grade_grading_model,
    g.graded_at AS grade_graded_at
"""

def _pg_annotations_subquery(*, filter_by_user: bool) -> str:
    user_clause = " AND n.user_id = ?" if filter_by_user else ""
    return f"""
    COALESCE((
        SELECT json_agg(
            json_build_object(
                'id', n.id,
                'article_id', n.article_id,
                'paragraph_index', n.paragraph_index,
                'start_offset', n.start_offset,
                'end_offset', n.end_offset,
                'quote_text', n.quote_text,
                'note_type', n.note_type,
                'theme_id', n.theme_id,
                'note_body', n.note_body,
                'created_at', n.created_at,
                'updated_at', n.updated_at
            )
            ORDER BY n.paragraph_index ASC, n.start_offset ASC, n.created_at ASC
        )
        FROM editorial_annotations n
        WHERE n.article_id = a.id{user_clause}
    ), '[]'::json) AS annotations_json
    """


_SORT_SQL: dict[EditorialSort, str] = {
    "score": "COALESCE(g.total_score, 0) DESC, a.published_at DESC, a.fetched_at DESC",
    "newest": "a.published_at DESC, a.fetched_at DESC",
    "bd_relevance": (
        "COALESCE(g.bd_relevance, 0) DESC, COALESCE(g.total_score, 0) DESC, "
        "a.published_at DESC"
    ),
    "global_influence": (
        "COALESCE(g.global_influence, 0) DESC, COALESCE(g.total_score, 0) DESC, "
        "a.published_at DESC"
    ),
    "analytical_depth": (
        "COALESCE(g.analytical_depth_score, 0) DESC, COALESCE(g.total_score, 0) DESC, "
        "a.published_at DESC"
    ),
}


_to_iso_utc = to_iso_utc
_from_iso_utc = from_iso_utc


def _pg_article_detail_sql(
    *,
    from_table: str = "editorial_articles",
    where_clause: str = "",
    include_user_state: bool = False,
) -> str:
    where_sql = f"\nWHERE {where_clause}" if where_clause else ""
    if include_user_state:
        study_cols = (
            "COALESCE(s.is_read, 0) AS is_read, "
            "COALESCE(s.is_bookmarked, 0) AS is_bookmarked"
        )
        study_join = (
            "\n        LEFT JOIN editorial_study_state s "
            "ON s.article_id = a.id AND s.user_id = ?"
        )
        ann_subquery = _pg_annotations_subquery(filter_by_user=True)
    else:
        study_cols = "0 AS is_read, 0 AS is_bookmarked"
        study_join = ""
        ann_subquery = "'[]'::json AS annotations_json"

    return f"""
        SELECT {_ARTICLE_DETAIL_BASE_COLS},
               {study_cols},
               {_GRADE_SELECT_COLS},
               {ann_subquery}
        FROM {from_table} a{study_join}
        LEFT JOIN editorial_grades g ON g.article_id = a.id{where_sql}
    """


def _detail_from_pg_row(row: Mapping[str, Any] | None) -> EditorialArticleDetail | None:
    if row is None:
        return None
    return _row_to_detail(row, _parse_annotations_json(row["annotations_json"]))


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _row_to_annotation(row: Mapping[str, Any]) -> EditorialAnnotation:
    return EditorialAnnotation(
        id=str(row["id"]),
        article_id=str(row["article_id"]),
        paragraph_index=int(row["paragraph_index"]),
        start_offset=int(row["start_offset"]),
        end_offset=int(row["end_offset"]),
        quote_text=str(row["quote_text"]),
        note_type=row["note_type"],
        theme_id=row["theme_id"],
        note_body=str(row["note_body"] or ""),
        created_at=_from_iso_utc(str(row["created_at"])),
        updated_at=_from_iso_utc(str(row["updated_at"])),
    )


def _parse_annotations_json(raw: Any) -> list[EditorialAnnotation]:
    if raw is None:
        return []
    items = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(items, list):
        return []
    return [_row_to_annotation(item) for item in items]


def _row_to_grade(row: Mapping[str, Any]) -> EditorialGrade | None:
    if row["grade_total_score"] is None:
        return None
    return EditorialGrade(
        total_score=int(row["grade_total_score"]),
        priority_tier=row["grade_priority_tier"],
        relevance_score=int(row["grade_relevance_score"]),
        bd_relevance=int(row["grade_bd_relevance"]),
        global_influence=int(row["grade_global_influence"]),
        analytical_depth_score=int(row["grade_analytical_depth_score"]),
        author_authority_score=int(row["grade_author_authority_score"]),
        essay_craft_score=int(row["grade_essay_craft_score"]),
        author_type=row["grade_author_type"],
        author_bio=row["grade_author_bio"],
        analytical_mode=row["grade_analytical_mode"],
        bcs_papers=json.loads(str(row["grade_bcs_papers_json"] or "[]")),
        verdict=str(row["grade_verdict"] or ""),
        grading_source=row["grade_grading_source"] or "heuristic",
        grading_model=row["grade_grading_model"],
        graded_at=_from_iso_utc(str(row["grade_graded_at"])),
    )


def _row_to_user_profile(row: Mapping[str, Any]) -> UserProfile:
    role: UserRole = "admin" if row["role"] == "admin" else "member"
    return UserProfile(
        user_id=str(row["user_id"]),
        email=str(row["email"]),
        display_name=str(row["display_name"]),
        bio=str(row["bio"] or ""),
        study_focus=str(row["study_focus"] or ""),
        role=role,
        is_active=bool(row["is_active"]),
        created_at=_from_iso_utc(str(row["created_at"])),
        updated_at=_from_iso_utc(str(row["updated_at"])),
    )


def _row_to_summary(row: Mapping[str, Any]) -> EditorialArticleSummary:
    owner_user_id = row["owner_user_id"] if "owner_user_id" in row.keys() else None
    return EditorialArticleSummary(
        id=str(row["id"]),
        source_id=str(row["source_id"]),
        source_name=str(row["source_name"]),
        scope=row["scope"],
        language=row["language"],
        url=row["url"],
        title=str(row["title"]),
        author=row["author"],
        published_at=_from_iso_utc(str(row["published_at"])),
        fetched_at=_from_iso_utc(str(row["fetched_at"])),
        word_count=int(row["word_count"]),
        reading_time_min=int(row["reading_time_min"]),
        summary=str(row["summary"] or ""),
        themes=json.loads(str(row["themes_json"] or "[]")),
        owner_user_id=str(owner_user_id) if owner_user_id else None,
        is_personal=bool(owner_user_id),
        is_manual=bool(row["is_manual"]),
        is_read=bool(row["is_read"]),
        is_bookmarked=bool(row["is_bookmarked"]),
        annotation_count=int(row["annotation_count"]),
        grade=_row_to_grade(row),
    )


def _row_to_detail(
    row: Mapping[str, Any], annotations: list[EditorialAnnotation]
) -> EditorialArticleDetail:
    paragraphs = json.loads(str(row["paragraphs_json"] or "[]"))
    owner_user_id = row["owner_user_id"] if "owner_user_id" in row.keys() else None
    return EditorialArticleDetail(
        id=str(row["id"]),
        source_id=str(row["source_id"]),
        source_name=str(row["source_name"]),
        scope=row["scope"],
        language=row["language"],
        url=row["url"],
        title=str(row["title"]),
        author=row["author"],
        published_at=_from_iso_utc(str(row["published_at"])),
        fetched_at=_from_iso_utc(str(row["fetched_at"])),
        word_count=int(row["word_count"]),
        reading_time_min=int(row["reading_time_min"]),
        summary=str(row["summary"] or ""),
        themes=json.loads(str(row["themes_json"] or "[]")),
        owner_user_id=str(owner_user_id) if owner_user_id else None,
        is_personal=bool(owner_user_id),
        is_manual=bool(row["is_manual"]),
        is_read=bool(row["is_read"]),
        is_bookmarked=bool(row["is_bookmarked"]),
        annotation_count=len(annotations),
        grade=_row_to_grade(row),
        paragraphs=paragraphs,
        annotations=annotations,
    )


def _insert_grade_sql(
    tx: DbSession, article_id: str, grade: EditorialGrade
) -> None:
    tx.execute(
        """
        INSERT INTO editorial_grades (
            article_id, total_score, priority_tier, relevance_score,
            bd_relevance, global_influence, analytical_depth_score,
            author_authority_score, essay_craft_score, author_type, author_bio,
            analytical_mode, bcs_papers_json, verdict, grading_source,
            grading_model, graded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(article_id) DO UPDATE SET
            total_score = EXCLUDED.total_score,
            priority_tier = EXCLUDED.priority_tier,
            relevance_score = EXCLUDED.relevance_score,
            bd_relevance = EXCLUDED.bd_relevance,
            global_influence = EXCLUDED.global_influence,
            analytical_depth_score = EXCLUDED.analytical_depth_score,
            author_authority_score = EXCLUDED.author_authority_score,
            essay_craft_score = EXCLUDED.essay_craft_score,
            author_type = EXCLUDED.author_type,
            author_bio = EXCLUDED.author_bio,
            analytical_mode = EXCLUDED.analytical_mode,
            bcs_papers_json = EXCLUDED.bcs_papers_json,
            verdict = EXCLUDED.verdict,
            grading_source = EXCLUDED.grading_source,
            grading_model = EXCLUDED.grading_model,
            graded_at = EXCLUDED.graded_at
        """,
        (
            article_id,
            grade.total_score,
            grade.priority_tier,
            grade.relevance_score,
            grade.bd_relevance,
            grade.global_influence,
            grade.analytical_depth_score,
            grade.author_authority_score,
            grade.essay_craft_score,
            grade.author_type,
            grade.author_bio,
            grade.analytical_mode,
            json.dumps(list(grade.bcs_papers), ensure_ascii=False),
            grade.verdict,
            grade.grading_source,
            grade.grading_model,
            _to_iso_utc(grade.graded_at),
        ),
    )


class EditorialStore:
    """Thread-safe SQLite / Neon Postgres store for editorials, annotations, and sync runs."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        *,
        database_url: str | None = None,
        unpooled_url: str | None = None,
    ) -> None:
        effective_path, effective_url, effective_unpooled = resolve_store_target(
            db_path,
            database_url=database_url,
            unpooled_url=unpooled_url,
        )
        self._db = Database(
            db_path=effective_path,
            database_url=effective_url,
            unpooled_url=effective_unpooled,
        )
        self.db_path = self._db.db_path
        if self._db.backend == "postgres":
            self._db.run_ddl(
                (*_SCHEMA_STATEMENTS, *_PG_MIGRATION_STATEMENTS, *_MULTIUSER_INDEX_STATEMENTS)
            )
        else:
            self._db.run_ddl(_SCHEMA_STATEMENTS)
            self._migrate_legacy_model_cooldowns()
            self._migrate_multiuser_sqlite()
            self._db.run_ddl(_MULTIUSER_INDEX_STATEMENTS)
        self._backfill_legacy_study_state()
        self.ensure_heuristic_grades()

    def _migrate_legacy_model_cooldowns(self) -> None:
        """Migrate rows from legacy SQLite editorial_model_cooldowns into model_cooldowns."""
        with self._db.transaction() as tx:
            exists = tx.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE type = 'table' AND name = 'editorial_model_cooldowns'"
            ).fetchone()
            if exists is None:
                return
            tx.execute(
                f"""
                INSERT INTO model_cooldowns (model, cooldown_until, reason, updated_at)
                SELECT model, cooldown_until, reason, updated_at
                FROM editorial_model_cooldowns
                WHERE 1 = 1
                ON CONFLICT (model) DO UPDATE SET {MODEL_COOLDOWN_CONFLICT_UPDATE}
                """
            )
            tx.execute("DROP TABLE editorial_model_cooldowns")

    def _migrate_multiuser_sqlite(self) -> None:
        """Upgrade legacy SQLite editorial_articles and editorial_annotations tables in place."""
        art_cols_rows = self._db.execute("PRAGMA table_info(editorial_articles)").fetchall()
        art_cols = {str(r["name"]) for r in art_cols_rows}
        schema_row = self._db.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'editorial_articles'"
        ).fetchone()
        table_sql = str(schema_row["sql"] or "") if schema_row else ""
        needs_article_rebuild = ("owner_user_id" not in art_cols) or (
            "UNIQUE" in table_sql.upper()
        )
        if needs_article_rebuild:
            owner_select = "owner_user_id" if "owner_user_id" in art_cols else "NULL"
            self._db.execute("PRAGMA foreign_keys = OFF")
            try:
                with self._db.transaction() as tx:
                    tx.execute(
                        """
                        CREATE TABLE editorial_articles_v2 (
                            id               TEXT PRIMARY KEY,
                            source_id        TEXT NOT NULL,
                            source_name      TEXT NOT NULL,
                            scope            TEXT NOT NULL CHECK (
                                scope IN ('bangladesh', 'international')
                            ),
                            language         TEXT NOT NULL CHECK (language IN ('bn', 'en')),
                            url              TEXT,
                            title            TEXT NOT NULL,
                            author           TEXT,
                            published_at     TEXT NOT NULL,
                            fetched_at       TEXT NOT NULL,
                            word_count       INTEGER NOT NULL DEFAULT 0,
                            reading_time_min INTEGER NOT NULL DEFAULT 1,
                            summary          TEXT NOT NULL DEFAULT '',
                            paragraphs_json  TEXT NOT NULL,
                            themes_json      TEXT NOT NULL DEFAULT '[]',
                            is_manual        INTEGER NOT NULL DEFAULT 0,
                            is_read          INTEGER NOT NULL DEFAULT 0,
                            is_bookmarked    INTEGER NOT NULL DEFAULT 0,
                            owner_user_id    TEXT
                        )
                        """
                    )
                    tx.execute(
                        f"""
                        INSERT INTO editorial_articles_v2 (
                            id, source_id, source_name, scope, language, url, title, author,
                            published_at, fetched_at, word_count, reading_time_min, summary,
                            paragraphs_json, themes_json, is_manual, is_read, is_bookmarked,
                            owner_user_id
                        )
                        SELECT id, source_id, source_name, scope, language, url, title, author,
                               published_at, fetched_at, word_count, reading_time_min, summary,
                               paragraphs_json, themes_json, is_manual, is_read, is_bookmarked,
                               {owner_select}
                        FROM editorial_articles
                        """
                    )
                    tx.execute("DROP TABLE editorial_articles")
                    tx.execute("ALTER TABLE editorial_articles_v2 RENAME TO editorial_articles")
                    tx.execute(
                        "CREATE INDEX IF NOT EXISTS idx_ed_articles_published "
                        "ON editorial_articles(published_at DESC)"
                    )
                    tx.execute(
                        "CREATE INDEX IF NOT EXISTS idx_ed_articles_scope "
                        "ON editorial_articles(scope, published_at DESC)"
                    )
                    tx.execute(
                        "CREATE INDEX IF NOT EXISTS idx_ed_articles_source "
                        "ON editorial_articles(source_id, published_at DESC)"
                    )
                    tx.execute(
                        "CREATE UNIQUE INDEX IF NOT EXISTS idx_ed_articles_shared_url "
                        "ON editorial_articles(url) "
                        "WHERE owner_user_id IS NULL AND url IS NOT NULL"
                    )
                    tx.execute(
                        "CREATE UNIQUE INDEX IF NOT EXISTS idx_ed_articles_personal_url "
                        "ON editorial_articles(owner_user_id, url) "
                        "WHERE owner_user_id IS NOT NULL AND url IS NOT NULL"
                    )
                    tx.execute(
                        "CREATE INDEX IF NOT EXISTS idx_ed_articles_owner "
                        "ON editorial_articles(owner_user_id, published_at DESC)"
                    )
            finally:
                self._db.execute("PRAGMA foreign_keys = ON")

        ann_cols_rows = self._db.execute("PRAGMA table_info(editorial_annotations)").fetchall()
        ann_cols = {str(r["name"]) for r in ann_cols_rows}
        if "user_id" not in ann_cols:
            with self._db.transaction() as tx:
                tx.execute(
                    "ALTER TABLE editorial_annotations "
                    "ADD COLUMN user_id TEXT NOT NULL DEFAULT '__legacy__'"
                )
                tx.execute(
                    "CREATE INDEX IF NOT EXISTS idx_ed_ann_user_article "
                    "ON editorial_annotations(user_id, article_id, paragraph_index, start_offset)"
                )

    def _backfill_legacy_study_state(self) -> None:
        """Move any legacy article-level read/bookmark flags into editorial_study_state."""
        has_legacy = self._db.execute(
            "SELECT 1 AS ok FROM editorial_articles "
            "WHERE is_read = 1 OR is_bookmarked = 1 LIMIT 1"
        ).fetchone()
        if has_legacy is None:
            return
        now_iso = _to_iso_utc(datetime.now(UTC))
        with self._db.transaction() as tx:
            tx.execute(
                """
                INSERT INTO editorial_study_state (
                    user_id, article_id, is_read, is_bookmarked, updated_at
                )
                SELECT ?, id, is_read, is_bookmarked, ?
                FROM editorial_articles
                WHERE is_read = 1 OR is_bookmarked = 1
                ON CONFLICT (user_id, article_id) DO NOTHING
                """,
                (LEGACY_USER_ID, now_iso),
            )
            tx.execute(
                "UPDATE editorial_articles SET is_read = 0, is_bookmarked = 0 "
                "WHERE is_read = 1 OR is_bookmarked = 1"
            )

    @property
    def backend(self) -> DbBackend:
        return self._db.backend

    def ping(self) -> bool:
        """Return True if the backing database responds to a health query."""
        return self._db.ping()

    def close(self) -> None:
        """Close the underlying database connection or pool."""
        self._db.close()

    def __enter__(self) -> EditorialStore:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # User Profiles, Admin Controls & Legacy Claim
    # ------------------------------------------------------------------

    def get_user_profile(self, user_id: str) -> UserProfile | None:
        """Return the UserProfile for ``user_id`` or None if not found."""
        row = self._db.execute(
            """
            SELECT user_id, email, display_name, bio, study_focus, role, is_active,
                   created_at, updated_at
            FROM user_profiles
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
        return _row_to_user_profile(row) if row is not None else None

    def get_user_by_email(self, email: str) -> UserProfile | None:
        """Return the UserProfile matching normalized ``email`` or None."""
        row = self._db.execute(
            """
            SELECT user_id, email, display_name, bio, study_focus, role, is_active,
                   created_at, updated_at
            FROM user_profiles
            WHERE LOWER(email) = LOWER(?)
            """,
            (email.strip(),),
        ).fetchone()
        return _row_to_user_profile(row) if row is not None else None

    def ensure_user_profile(
        self,
        *,
        user_id: str,
        email: str,
        display_name: str,
        default_role: UserRole = "member",
        now_utc: datetime | None = None,
    ) -> tuple[UserProfile, bool]:
        """Ensure a user_profiles row exists for ``user_id``; returns (profile, created)."""
        norm_email = email.strip().lower()
        clean_name = display_name.strip() or norm_email.split("@", 1)[0] or "Reader"
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))

        with self._db.transaction() as tx:
            existing = tx.execute(
                """
                SELECT user_id, email, display_name, bio, study_focus, role, is_active,
                       created_at, updated_at
                FROM user_profiles
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
            if existing is not None:
                profile = _row_to_user_profile(existing)
                # Keep email synced if changed and promote if caller mandates admin.
                if (
                    default_role == "admin"
                    and profile.role != "admin"
                ) or (norm_email and profile.email.lower() != norm_email):
                    next_role: UserRole = (
                        "admin" if default_role == "admin" else profile.role
                    )
                    updated_row = tx.execute(
                        """
                        UPDATE user_profiles
                        SET email = ?, role = ?, updated_at = ?
                        WHERE user_id = ?
                        RETURNING user_id, email, display_name, bio, study_focus, role,
                                  is_active, created_at, updated_at
                        """,
                        (norm_email or profile.email, next_role, now_iso, user_id),
                    ).fetchone()
                    if updated_row is not None:
                        return (_row_to_user_profile(updated_row), False)
                return (profile, False)

            inserted_row = tx.execute(
                """
                INSERT INTO user_profiles (
                    user_id, email, display_name, bio, study_focus, role, is_active,
                    created_at, updated_at
                ) VALUES (?, ?, ?, '', '', ?, 1, ?, ?)
                ON CONFLICT (user_id) DO NOTHING
                RETURNING user_id, email, display_name, bio, study_focus, role,
                          is_active, created_at, updated_at
                """,
                (user_id, norm_email, clean_name, default_role, now_iso, now_iso),
            ).fetchone()
            if inserted_row is not None:
                return (_row_to_user_profile(inserted_row), True)

            row_after = tx.execute(
                """
                SELECT user_id, email, display_name, bio, study_focus, role, is_active,
                       created_at, updated_at
                FROM user_profiles
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
            if row_after is None:  # pragma: no cover - unreachable after insert/conflict
                raise RuntimeError(f"Failed to load user profile {user_id!r}")
            return (_row_to_user_profile(row_after), False)

    def update_user_profile(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        bio: str | None = None,
        study_focus: str | None = None,
        now_utc: datetime | None = None,
    ) -> UserProfile | None:
        """Update Member profile fields in 1 RTT."""
        updates: list[str] = []
        params: list[object] = []
        if display_name is not None:
            updates.append("display_name = ?")
            params.append(display_name)
        if bio is not None:
            updates.append("bio = ?")
            params.append(bio)
        if study_focus is not None:
            updates.append("study_focus = ?")
            params.append(study_focus)
        if not updates:
            return self.get_user_profile(user_id)

        updates.append("updated_at = ?")
        params.append(_to_iso_utc(now_utc or datetime.now(UTC)))
        row = self._db.execute(
            f"""
            UPDATE user_profiles
            SET {', '.join(updates)}
            WHERE user_id = ?
            RETURNING user_id, email, display_name, bio, study_focus, role,
                      is_active, created_at, updated_at
            """,
            [*params, user_id],
        ).fetchone()
        return _row_to_user_profile(row) if row is not None else None

    def update_user_admin_fields(
        self,
        user_id: str,
        *,
        role: UserRole | None = None,
        is_active: bool | None = None,
        now_utc: datetime | None = None,
    ) -> UserProfile | None:
        """Update Admin-managed role or active status for a user in 1 RTT."""
        updates: list[str] = []
        params: list[object] = []
        if role is not None:
            updates.append("role = ?")
            params.append(role)
        if is_active is not None:
            updates.append("is_active = ?")
            params.append(1 if is_active else 0)
        if not updates:
            return self.get_user_profile(user_id)

        updates.append("updated_at = ?")
        params.append(_to_iso_utc(now_utc or datetime.now(UTC)))
        row = self._db.execute(
            f"""
            UPDATE user_profiles
            SET {', '.join(updates)}
            WHERE user_id = ?
            RETURNING user_id, email, display_name, bio, study_focus, role,
                      is_active, created_at, updated_at
            """,
            [*params, user_id],
        ).fetchone()
        return _row_to_user_profile(row) if row is not None else None

    def count_active_admins(self) -> int:
        """Return the number of active Admin accounts."""
        row = self._db.execute(
            "SELECT COUNT(*) AS cnt FROM user_profiles WHERE role = 'admin' AND is_active = 1"
        ).fetchone()
        return int(row["cnt"]) if row is not None else 0

    def list_users_with_stats(self) -> list[AdminUserSummary]:
        """List all Member & Admin accounts with artifact counts in 1 RTT."""
        rows = self._db.execute(
            """
            SELECT u.user_id, u.email, u.display_name, u.bio, u.study_focus,
                   u.role, u.is_active, u.created_at, u.updated_at,
                   COALESCE(n.ann_cnt, 0) AS annotations_count,
                   COALESCE(p.ed_cnt, 0) AS personal_editorials_count
            FROM user_profiles u
            LEFT JOIN (
                SELECT user_id, COUNT(*) AS ann_cnt
                FROM editorial_annotations
                GROUP BY user_id
            ) n ON n.user_id = u.user_id
            LEFT JOIN (
                SELECT owner_user_id, COUNT(*) AS ed_cnt
                FROM editorial_articles
                WHERE owner_user_id IS NOT NULL
                GROUP BY owner_user_id
            ) p ON p.owner_user_id = u.user_id
            ORDER BY CASE WHEN u.role = 'admin' THEN 0 ELSE 1 END ASC, u.created_at ASC
            """
        ).fetchall()
        out: list[AdminUserSummary] = []
        for row in rows:
            base = _row_to_user_profile(row)
            out.append(
                AdminUserSummary(
                    **base.model_dump(),
                    annotations_count=int(row["annotations_count"]),
                    personal_editorials_count=int(row["personal_editorials_count"]),
                )
            )
        return out

    def delete_user_cascade(self, user_id: str) -> bool:
        """Delete a Member profile and cascade Study State, Annotations, and Personal Editorials."""
        with self._db.transaction() as tx:
            tx.execute("DELETE FROM editorial_study_state WHERE user_id = ?", (user_id,))
            tx.execute("DELETE FROM editorial_annotations WHERE user_id = ?", (user_id,))
            tx.execute("DELETE FROM editorial_articles WHERE owner_user_id = ?", (user_id,))
            cur = tx.execute("DELETE FROM user_profiles WHERE user_id = ?", (user_id,))
            return cur.rowcount > 0

    def has_unclaimed_legacy_data(self) -> bool:
        """Return True if any __legacy__ annotations or study states remain unclaimed."""
        row = self._db.execute(
            """
            SELECT 1 AS ok
            WHERE EXISTS (SELECT 1 FROM editorial_annotations WHERE user_id = ?)
               OR EXISTS (SELECT 1 FROM editorial_study_state WHERE user_id = ?)
            """,
            (LEGACY_USER_ID, LEGACY_USER_ID),
        ).fetchone()
        return row is not None

    def claim_legacy_data(self, user_id: str) -> dict[str, int]:
        """Atomically assign any __legacy__ annotations and study state rows to ``user_id``."""
        with self._db.transaction() as tx:
            ann_cur = tx.execute(
                "UPDATE editorial_annotations SET user_id = ? WHERE user_id = ?",
                (user_id, LEGACY_USER_ID),
            )
            legacy_states = tx.execute(
                """
                SELECT article_id, is_read, is_bookmarked, updated_at
                FROM editorial_study_state
                WHERE user_id = ?
                """,
                (LEGACY_USER_ID,),
            ).fetchall()
            claimed_states = 0
            for st in legacy_states:
                tx.execute(
                    """
                    INSERT INTO editorial_study_state (
                        user_id, article_id, is_read, is_bookmarked, updated_at
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (user_id, article_id) DO UPDATE SET
                        is_read = CASE
                            WHEN editorial_study_state.is_read = 1 OR EXCLUDED.is_read = 1
                            THEN 1 ELSE 0
                        END,
                        is_bookmarked = CASE
                            WHEN editorial_study_state.is_bookmarked = 1
                              OR EXCLUDED.is_bookmarked = 1
                            THEN 1 ELSE 0
                        END,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        user_id,
                        st["article_id"],
                        int(st["is_read"]),
                        int(st["is_bookmarked"]),
                        st["updated_at"],
                    ),
                )
                claimed_states += 1
            if legacy_states:
                tx.execute(
                    "DELETE FROM editorial_study_state WHERE user_id = ?",
                    (LEGACY_USER_ID,),
                )
        return {
            "annotations": max(0, ann_cur.rowcount),
            "study_states": claimed_states,
        }

    def sync_visitor_data(
        self,
        *,
        user_id: str,
        study_states: Sequence[VisitorStudyStateSync],
        annotations: Sequence[CreateAnnotationRequest],
        now_utc: datetime | None = None,
    ) -> SyncVisitorResponse:
        """Merge Visitor localStorage study states & annotations into ``user_id``."""
        now_dt = now_utc or datetime.now(UTC)
        now_iso = _to_iso_utc(now_dt)
        synced_states = 0
        synced_anns = 0
        skipped_anns = 0

        article_ids = {s.article_id for s in study_states if s.is_read or s.is_bookmarked}
        article_ids.update(a.article_id for a in annotations)
        if not article_ids:
            return SyncVisitorResponse()

        with self._db.transaction() as tx:
            placeholders = ", ".join("?" for _ in article_ids)
            art_rows = tx.execute(
                f"""
                SELECT id, paragraphs_json
                FROM editorial_articles
                WHERE id IN ({placeholders})
                  AND (owner_user_id IS NULL OR owner_user_id = ?)
                """,
                [*article_ids, user_id],
            ).fetchall()
            paragraphs_by_id: dict[str, list[str]] = {
                str(r["id"]): json.loads(str(r["paragraphs_json"] or "[]"))
                for r in art_rows
            }

            for state_item in study_states:
                if not state_item.is_read and not state_item.is_bookmarked:
                    continue
                if state_item.article_id not in paragraphs_by_id:
                    continue
                tx.execute(
                    """
                    INSERT INTO editorial_study_state (
                        user_id, article_id, is_read, is_bookmarked, updated_at
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (user_id, article_id) DO UPDATE SET
                        is_read = CASE
                            WHEN editorial_study_state.is_read = 1 OR EXCLUDED.is_read = 1
                            THEN 1 ELSE 0
                        END,
                        is_bookmarked = CASE
                            WHEN editorial_study_state.is_bookmarked = 1
                              OR EXCLUDED.is_bookmarked = 1
                            THEN 1 ELSE 0
                        END,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (
                        user_id,
                        state_item.article_id,
                        1 if state_item.is_read else 0,
                        1 if state_item.is_bookmarked else 0,
                        now_iso,
                    ),
                )
                synced_states += 1

            existing_ann_rows = tx.execute(
                """
                SELECT article_id, paragraph_index, start_offset, end_offset, quote_text
                FROM editorial_annotations
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchall()
            existing_keys = {
                (
                    str(r["article_id"]),
                    int(r["paragraph_index"]),
                    int(r["start_offset"]),
                    int(r["end_offset"]),
                    str(r["quote_text"]),
                )
                for r in existing_ann_rows
            }

            for ann_item in annotations:
                paragraphs = paragraphs_by_id.get(ann_item.article_id)
                if paragraphs is None:
                    skipped_anns += 1
                    continue
                if ann_item.paragraph_index < 0 or ann_item.paragraph_index >= len(paragraphs):
                    skipped_anns += 1
                    continue
                p_text = strip_markdown_block(paragraphs[ann_item.paragraph_index])
                if (
                    ann_item.start_offset < 0
                    or ann_item.end_offset <= ann_item.start_offset
                    or ann_item.end_offset > len(p_text)
                ):
                    skipped_anns += 1
                    continue

                quote = ann_item.quote_text or p_text[ann_item.start_offset : ann_item.end_offset]
                dedupe_key = (
                    ann_item.article_id,
                    ann_item.paragraph_index,
                    ann_item.start_offset,
                    ann_item.end_offset,
                    quote,
                )
                if dedupe_key in existing_keys:
                    skipped_anns += 1
                    continue
                existing_keys.add(dedupe_key)

                tx.execute(
                    """
                    INSERT INTO editorial_annotations (
                        id, article_id, paragraph_index, start_offset, end_offset,
                        quote_text, note_type, theme_id, note_body, created_at, updated_at,
                        user_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"ann_{uuid4().hex[:16]}",
                        ann_item.article_id,
                        ann_item.paragraph_index,
                        ann_item.start_offset,
                        ann_item.end_offset,
                        quote,
                        ann_item.note_type,
                        ann_item.theme_id,
                        ann_item.note_body,
                        now_iso,
                        now_iso,
                        user_id,
                    ),
                )
                synced_anns += 1

        return SyncVisitorResponse(
            synced_study_states=synced_states,
            synced_annotations=synced_anns,
            skipped_annotations=skipped_anns,
        )

    # ------------------------------------------------------------------
    # Articles, Study State & Annotations
    # ------------------------------------------------------------------

    def existing_urls(self) -> set[str]:
        """Return all canonical Shared Editorial URLs currently persisted."""
        rows = self._db.execute(
            "SELECT url FROM editorial_articles WHERE url IS NOT NULL AND owner_user_id IS NULL"
        ).fetchall()
        return {str(row["url"]) for row in rows if row["url"]}

    def insert_scraped_article(
        self,
        *,
        article_id: str,
        source_id: str,
        source_name: str,
        scope: EditorialScope,
        language: Language,
        url: str,
        title: str,
        author: str | None,
        published_at: datetime,
        fetched_at: datetime,
        word_count: int,
        reading_time_min: int,
        summary: str,
        paragraphs: Sequence[str],
        themes: Sequence[str],
        is_manual: bool = False,
        owner_user_id: str | None = None,
    ) -> tuple[str, bool]:
        """Insert a scraped/imported article if its URL/ID does not already exist in scope.

        Never overwrites existing ``paragraphs_json`` so annotation offsets remain intact.
        Returns ``(existing_or_new_id, inserted)``.
        """
        pub_iso = _to_iso_utc(published_at)
        fetch_iso = _to_iso_utc(fetched_at)
        paragraphs_json = json.dumps(list(paragraphs), ensure_ascii=False)
        themes_json = json.dumps(list(themes), ensure_ascii=False)
        heuristic_grade = grade_editorial_heuristic(
            title=title,
            paragraphs=[strip_markdown_block(p) for p in paragraphs],
            source_id=source_id,
            source_name=source_name,
            scope=scope,
            author=author,
            word_count=word_count,
            themes=themes,
            now_utc=fetched_at,
        )

        with self._db.transaction() as tx:
            if owner_user_id is None:
                existing = tx.execute(
                    "SELECT id FROM editorial_articles "
                    "WHERE (owner_user_id IS NULL AND url = ?) OR id = ?",
                    (url, article_id),
                ).fetchone()
            else:
                existing = tx.execute(
                    "SELECT id FROM editorial_articles "
                    "WHERE owner_user_id = ? AND url = ?",
                    (owner_user_id, url),
                ).fetchone()
            if existing is not None:
                return (str(existing["id"]), False)

            effective_id = article_id
            if owner_user_id is not None:
                id_conflict = tx.execute(
                    "SELECT 1 FROM editorial_articles WHERE id = ?",
                    (effective_id,),
                ).fetchone()
                if id_conflict is not None:
                    effective_id = f"personal_{uuid4().hex[:16]}"

            tx.execute(
                """
                INSERT INTO editorial_articles (
                    id, source_id, source_name, scope, language, url, title, author,
                    published_at, fetched_at, word_count, reading_time_min, summary,
                    paragraphs_json, themes_json, is_manual, is_read, is_bookmarked,
                    owner_user_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?)
                """,
                (
                    effective_id,
                    source_id,
                    source_name,
                    scope,
                    language,
                    url,
                    title,
                    author,
                    pub_iso,
                    fetch_iso,
                    word_count,
                    reading_time_min,
                    summary,
                    paragraphs_json,
                    themes_json,
                    1 if is_manual else 0,
                    owner_user_id,
                ),
            )
            _insert_grade_sql(tx, effective_id, heuristic_grade)
        return (effective_id, True)

    def insert_manual_article(
        self,
        *,
        source_name: str,
        scope: EditorialScope,
        language: Language,
        title: str,
        author: str | None,
        url: str | None,
        published_at: datetime,
        fetched_at: datetime,
        word_count: int,
        reading_time_min: int,
        summary: str,
        paragraphs: Sequence[str],
        themes: Sequence[str],
        source_id: str = "manual",
        owner_user_id: str | None = None,
    ) -> EditorialArticleDetail:
        """Persist a manually submitted Shared or Personal editorial and return its full detail."""
        article_id = f"manual_{uuid4().hex[:16]}"
        pub_iso = _to_iso_utc(published_at)
        fetch_iso = _to_iso_utc(fetched_at)
        paragraphs_list = list(paragraphs)
        themes_list = list(themes)
        paragraphs_json = json.dumps(paragraphs_list, ensure_ascii=False)
        themes_json = json.dumps(themes_list, ensure_ascii=False)
        heuristic_grade = grade_editorial_heuristic(
            title=title,
            paragraphs=[strip_markdown_block(p) for p in paragraphs_list],
            source_id=source_id,
            source_name=source_name,
            scope=scope,
            author=author,
            word_count=word_count,
            themes=themes_list,
            now_utc=fetched_at,
        )

        with self._db.transaction() as tx:
            if url is not None:
                if owner_user_id is None:
                    existing = tx.execute(
                        "SELECT id FROM editorial_articles "
                        "WHERE owner_user_id IS NULL AND url = ?",
                        (url,),
                    ).fetchone()
                else:
                    existing = tx.execute(
                        "SELECT id FROM editorial_articles "
                        "WHERE owner_user_id = ? AND url = ?",
                        (owner_user_id, url),
                    ).fetchone()
                if existing is not None:
                    raise ValueError(f"Editorial with URL {url!r} already exists")

            tx.execute(
                """
                INSERT INTO editorial_articles (
                    id, source_id, source_name, scope, language, url, title, author,
                    published_at, fetched_at, word_count, reading_time_min, summary,
                    paragraphs_json, themes_json, is_manual, is_read, is_bookmarked,
                    owner_user_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, ?)
                """,
                (
                    article_id,
                    source_id,
                    source_name,
                    scope,
                    language,
                    url,
                    title,
                    author,
                    pub_iso,
                    fetch_iso,
                    word_count,
                    reading_time_min,
                    summary,
                    paragraphs_json,
                    themes_json,
                    owner_user_id,
                ),
            )
            _insert_grade_sql(tx, article_id, heuristic_grade)

        return EditorialArticleDetail(
            id=article_id,
            source_id=source_id,
            source_name=source_name,
            scope=scope,
            language=language,
            url=url,
            title=title,
            author=author,
            published_at=_from_iso_utc(pub_iso),
            fetched_at=_from_iso_utc(fetch_iso),
            word_count=word_count,
            reading_time_min=reading_time_min,
            summary=summary,
            themes=themes_list,
            owner_user_id=owner_user_id,
            is_personal=bool(owner_user_id),
            is_manual=True,
            is_read=False,
            is_bookmarked=False,
            annotation_count=0,
            grade=heuristic_grade,
            paragraphs=paragraphs_list,
            annotations=[],
        )

    def list_articles(
        self,
        *,
        user_id: str | None = None,
        scope: EditorialScope | None = None,
        source_id: str | None = None,
        theme: str | None = None,
        bookmarked: bool | None = None,
        unread: bool | None = None,
        priority: PriorityTier | None = None,
        author_type: AuthorType | None = None,
        analytical_mode: AnalyticalMode | None = None,
        bcs_paper: BcsPaperFit | None = None,
        min_score: int | None = None,
        sort: EditorialSort = "score",
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[EditorialArticleSummary]]:
        """Query editorial summaries matching filters & sort order in a single RTT."""
        clauses: list[str] = []
        params: list[object] = []

        if user_id is None:
            clauses.append("a.owner_user_id IS NULL")
        else:
            clauses.append("(a.owner_user_id IS NULL OR a.owner_user_id = ?)")
            params.append(user_id)

        if scope is not None:
            clauses.append("a.scope = ?")
            params.append(scope)
        if source_id:
            clauses.append("a.source_id = ?")
            params.append(source_id)
        if theme:
            clauses.append(json_array_contains_expr("a.themes_json", self._db.backend))
            params.append(theme)

        if user_id is None:
            if bookmarked is True or unread is False:
                clauses.append("1 = 0")
        else:
            if bookmarked is True:
                clauses.append("COALESCE(s.is_bookmarked, 0) = 1")
            elif bookmarked is False:
                clauses.append("COALESCE(s.is_bookmarked, 0) = 0")
            if unread is True:
                clauses.append("COALESCE(s.is_read, 0) = 0")
            elif unread is False:
                clauses.append("COALESCE(s.is_read, 0) = 1")

        if priority is not None:
            clauses.append("g.priority_tier = ?")
            params.append(priority)
        if author_type is not None:
            clauses.append("g.author_type = ?")
            params.append(author_type)
        if analytical_mode is not None:
            clauses.append("g.analytical_mode = ?")
            params.append(analytical_mode)
        if bcs_paper is not None:
            clauses.append(json_array_contains_expr("g.bcs_papers_json", self._db.backend))
            params.append(bcs_paper)
        if min_score is not None:
            clauses.append("COALESCE(g.total_score, 0) >= ?")
            params.append(min_score)
        if q and q.strip():
            like_val = f"%{_escape_like(q.strip().lower())}%"
            clauses.append(
                "(LOWER(a.title) LIKE ? ESCAPE '\\' "
                "OR LOWER(a.summary) LIKE ? ESCAPE '\\' "
                "OR LOWER(a.source_name) LIKE ? ESCAPE '\\' "
                "OR LOWER(COALESCE(a.author, '')) LIKE ? ESCAPE '\\' "
                "OR LOWER(COALESCE(g.verdict, '')) LIKE ? ESCAPE '\\' "
                "OR LOWER(a.paragraphs_json) LIKE ? ESCAPE '\\')"
            )
            params.extend([like_val, like_val, like_val, like_val, like_val, like_val])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_sql = _SORT_SQL.get(sort, _SORT_SQL["score"])

        if user_id is None:
            study_select = (
                "0 AS is_read, 0 AS is_bookmarked, 0 AS annotation_count"
            )
            user_joins = ""
            join_params: list[object] = []
            cnt_study_join = ""
            cnt_join_params: list[object] = []
        else:
            study_select = (
                "COALESCE(s.is_read, 0) AS is_read, "
                "COALESCE(s.is_bookmarked, 0) AS is_bookmarked, "
                "COALESCE(n.annotation_count, 0) AS annotation_count"
            )
            user_joins = """
            LEFT JOIN editorial_study_state s
                ON s.article_id = a.id AND s.user_id = ?
            LEFT JOIN (
                SELECT article_id, COUNT(*) AS annotation_count
                FROM editorial_annotations
                WHERE user_id = ?
                GROUP BY article_id
            ) n ON n.article_id = a.id
            """
            join_params = [user_id, user_id]
            cnt_study_join = (
                "LEFT JOIN editorial_study_state s "
                "ON s.article_id = a.id AND s.user_id = ?"
            )
            cnt_join_params = [user_id]

        rows = self._db.execute(
            f"""
            SELECT COUNT(*) OVER() AS total_cnt,
                   {_ARTICLE_SUMMARY_BASE_COLS},
                   {study_select},
                   {_GRADE_SELECT_COLS}
            FROM editorial_articles a
            {user_joins}
            LEFT JOIN editorial_grades g ON g.article_id = a.id
            {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            [*join_params, *params, limit, offset],
        ).fetchall()

        if rows:
            total = int(rows[0]["total_cnt"])
        elif offset == 0:
            total = 0
        else:
            cnt_row = self._db.execute(
                f"""
                SELECT COUNT(*) AS cnt
                FROM editorial_articles a
                {cnt_study_join}
                LEFT JOIN editorial_grades g ON g.article_id = a.id
                {where_sql}
                """,
                [*cnt_join_params, *params],
            ).fetchone()
            total = int(cnt_row["cnt"]) if cnt_row else 0

        return (total, [_row_to_summary(row) for row in rows])

    def _fetch_pg_detail(
        self, sql: str, params: Sequence[Any]
    ) -> EditorialArticleDetail | None:
        row = self._db.execute(sql, params).fetchone()
        return _detail_from_pg_row(row)

    def get_article(
        self, article_id: str, *, user_id: str | None = None
    ) -> EditorialArticleDetail | None:
        """Return a single visible editorial article with per-user state & annotations."""
        if self._db.backend == "postgres":
            if user_id is None:
                return self._fetch_pg_detail(
                    _pg_article_detail_sql(
                        where_clause="a.id = ? AND a.owner_user_id IS NULL",
                        include_user_state=False,
                    ),
                    (article_id,),
                )
            return self._fetch_pg_detail(
                _pg_article_detail_sql(
                    where_clause="a.id = ? AND (a.owner_user_id IS NULL OR a.owner_user_id = ?)",
                    include_user_state=True,
                ),
                (user_id, user_id, article_id, user_id),
            )

        with self._db.transaction() as tx:
            if user_id is None:
                row = tx.execute(
                    f"""
                    SELECT {_ARTICLE_DETAIL_BASE_COLS},
                           0 AS is_read, 0 AS is_bookmarked,
                           {_GRADE_SELECT_COLS}
                    FROM editorial_articles a
                    LEFT JOIN editorial_grades g ON g.article_id = a.id
                    WHERE a.id = ? AND a.owner_user_id IS NULL
                    """,
                    (article_id,),
                ).fetchone()
                if row is None:
                    return None
                return _row_to_detail(row, [])

            row = tx.execute(
                f"""
                SELECT {_ARTICLE_DETAIL_BASE_COLS},
                       COALESCE(s.is_read, 0) AS is_read,
                       COALESCE(s.is_bookmarked, 0) AS is_bookmarked,
                       {_GRADE_SELECT_COLS}
                FROM editorial_articles a
                LEFT JOIN editorial_study_state s
                    ON s.article_id = a.id AND s.user_id = ?
                LEFT JOIN editorial_grades g ON g.article_id = a.id
                WHERE a.id = ? AND (a.owner_user_id IS NULL OR a.owner_user_id = ?)
                """,
                (user_id, article_id, user_id),
            ).fetchone()
            if row is None:
                return None

            ann_rows = tx.execute(
                """
                SELECT id, article_id, paragraph_index, start_offset, end_offset,
                       quote_text, note_type, theme_id, note_body, created_at, updated_at
                FROM editorial_annotations
                WHERE article_id = ? AND user_id = ?
                ORDER BY paragraph_index ASC, start_offset ASC, created_at ASC
                """,
                (article_id, user_id),
            ).fetchall()

        return _row_to_detail(row, [_row_to_annotation(r) for r in ann_rows])

    def get_article_by_url(
        self,
        url: str,
        *,
        user_id: str | None = None,
        owner_user_id: str | None = None,
    ) -> EditorialArticleDetail | None:
        """Return an editorial detail record by canonical URL within shared or owner scope."""
        if self._db.backend == "postgres":
            if owner_user_id is None:
                if user_id is None:
                    return self._fetch_pg_detail(
                        _pg_article_detail_sql(
                            where_clause="a.url = ? AND a.owner_user_id IS NULL",
                            include_user_state=False,
                        ),
                        (url,),
                    )
                return self._fetch_pg_detail(
                    _pg_article_detail_sql(
                        where_clause="a.url = ? AND a.owner_user_id IS NULL",
                        include_user_state=True,
                    ),
                    (user_id, user_id, url),
                )
            effective_uid = user_id or owner_user_id
            return self._fetch_pg_detail(
                _pg_article_detail_sql(
                    where_clause="a.url = ? AND a.owner_user_id = ?",
                    include_user_state=True,
                ),
                (effective_uid, effective_uid, url, owner_user_id),
            )

        if owner_user_id is None:
            row = self._db.execute(
                "SELECT id FROM editorial_articles WHERE url = ? AND owner_user_id IS NULL",
                (url,),
            ).fetchone()
        else:
            row = self._db.execute(
                "SELECT id FROM editorial_articles WHERE url = ? AND owner_user_id = ?",
                (url, owner_user_id),
            ).fetchone()
        if row is None:
            return None
        return self.get_article(str(row["id"]), user_id=user_id)

    def get_article_owner(self, article_id: str) -> tuple[bool, str | None]:
        """Return ``(exists, owner_user_id)`` for authorization checks."""
        row = self._db.execute(
            "SELECT owner_user_id FROM editorial_articles WHERE id = ?",
            (article_id,),
        ).fetchone()
        if row is None:
            return (False, None)
        owner = row["owner_user_id"]
        return (True, str(owner) if owner else None)

    def set_study_state(
        self,
        *,
        user_id: str,
        article_id: str,
        is_read: bool | None = None,
        is_bookmarked: bool | None = None,
        now_utc: datetime | None = None,
    ) -> EditorialArticleDetail | None:
        """Upsert per-Member read/bookmark flags and return updated detail."""
        if is_read is None and is_bookmarked is None:
            return self.get_article(article_id, user_id=user_id)

        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        init_read = 1 if is_read else 0
        init_bookmarked = 1 if is_bookmarked else 0
        upd_read = (1 if is_read else 0) if is_read is not None else None
        upd_bookmarked = (1 if is_bookmarked else 0) if is_bookmarked is not None else None

        if self._db.backend == "postgres":
            ann_sub = _pg_annotations_subquery(filter_by_user=True)
            sql = f"""
                WITH target AS (
                    SELECT id
                    FROM editorial_articles
                    WHERE id = ? AND (owner_user_id IS NULL OR owner_user_id = ?)
                ),
                upserted AS (
                    INSERT INTO editorial_study_state (
                        user_id, article_id, is_read, is_bookmarked, updated_at
                    )
                    SELECT ?, id, ?, ?, ?
                    FROM target
                    ON CONFLICT (user_id, article_id) DO UPDATE SET
                        is_read = COALESCE(?, editorial_study_state.is_read),
                        is_bookmarked = COALESCE(?, editorial_study_state.is_bookmarked),
                        updated_at = EXCLUDED.updated_at
                    RETURNING article_id, is_read, is_bookmarked
                )
                SELECT {_ARTICLE_DETAIL_BASE_COLS},
                       u.is_read AS is_read,
                       u.is_bookmarked AS is_bookmarked,
                       {_GRADE_SELECT_COLS},
                       {ann_sub}
                FROM upserted u
                JOIN editorial_articles a ON a.id = u.article_id
                LEFT JOIN editorial_grades g ON g.article_id = a.id
            """
            return self._fetch_pg_detail(
                sql,
                (
                    article_id,
                    user_id,
                    user_id,
                    init_read,
                    init_bookmarked,
                    now_iso,
                    upd_read,
                    upd_bookmarked,
                    user_id,
                ),
            )

        with self._db.transaction() as tx:
            visible = tx.execute(
                "SELECT 1 AS ok FROM editorial_articles "
                "WHERE id = ? AND (owner_user_id IS NULL OR owner_user_id = ?)",
                (article_id, user_id),
            ).fetchone()
            if visible is None:
                return None

            tx.execute(
                """
                INSERT INTO editorial_study_state (
                    user_id, article_id, is_read, is_bookmarked, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (user_id, article_id) DO UPDATE SET
                    is_read = COALESCE(?, editorial_study_state.is_read),
                    is_bookmarked = COALESCE(?, editorial_study_state.is_bookmarked),
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    user_id,
                    article_id,
                    init_read,
                    init_bookmarked,
                    now_iso,
                    upd_read,
                    upd_bookmarked,
                ),
            )
        return self.get_article(article_id, user_id=user_id)

    def update_article(
        self,
        article_id: str,
        *,
        user_id: str | None = None,
        is_read: bool | None = None,
        is_bookmarked: bool | None = None,
        themes: Sequence[str] | None = None,
        title: str | None = None,
        paragraphs: Sequence[str] | None = None,
        word_count: int | None = None,
        reading_time_min: int | None = None,
        summary: str | None = None,
        language: Language | None = None,
    ) -> EditorialArticleDetail | None:
        """Update per-user Study State, themes, title, or Markdown body paragraphs."""
        updates: list[str] = []
        params: list[object] = []

        if themes is not None:
            updates.append("themes_json = ?")
            params.append(json.dumps(list(themes), ensure_ascii=False))
        if title is not None:
            updates.append("title = ?")
            params.append(title)
        if paragraphs is not None:
            updates.append("paragraphs_json = ?")
            params.append(json.dumps(list(paragraphs), ensure_ascii=False))
        if word_count is not None:
            updates.append("word_count = ?")
            params.append(word_count)
        if reading_time_min is not None:
            updates.append("reading_time_min = ?")
            params.append(reading_time_min)
        if summary is not None:
            updates.append("summary = ?")
            params.append(summary)
        if language is not None:
            updates.append("language = ?")
            params.append(language)

        has_study_updates = is_read is not None or is_bookmarked is not None
        if has_study_updates and user_id is None:
            raise ValueError("user_id is required to update Study State")

        if has_study_updates and not updates and paragraphs is None:
            assert user_id is not None
            return self.set_study_state(
                user_id=user_id,
                article_id=article_id,
                is_read=is_read,
                is_bookmarked=is_bookmarked,
            )

        # Fast 1-RTT CTE path on Postgres when body paragraphs & study state are untouched.
        if (
            self._db.backend == "postgres"
            and updates
            and paragraphs is None
            and not has_study_updates
        ):
            detail_select = _pg_article_detail_sql(
                from_table="updated",
                include_user_state=(user_id is not None),
            )
            cte_params: list[object] = [*params, article_id]
            if user_id is not None:
                cte_params.extend([user_id, user_id])
            return self._fetch_pg_detail(
                f"""
                WITH updated AS (
                    UPDATE editorial_articles
                    SET {', '.join(updates)}
                    WHERE id = ?
                    RETURNING *
                )
                {detail_select}
                """,
                cte_params,
            )

        if not updates and paragraphs is None and not has_study_updates:
            return self.get_article(article_id, user_id=user_id)

        with self._db.transaction() as tx:
            if updates:
                cur = tx.execute(
                    f"UPDATE editorial_articles SET {', '.join(updates)} WHERE id = ?",
                    [*params, article_id],
                )
                if cur.rowcount == 0:
                    return None
            else:
                exists = tx.execute(
                    "SELECT 1 AS ok FROM editorial_articles WHERE id = ?",
                    (article_id,),
                ).fetchone()
                if exists is None:
                    return None

            if paragraphs is not None:
                self._reanchor_annotations(tx, article_id, list(paragraphs))

        if has_study_updates and user_id is not None:
            return self.set_study_state(
                user_id=user_id,
                article_id=article_id,
                is_read=is_read,
                is_bookmarked=is_bookmarked,
            )

        return self.get_article(article_id, user_id=user_id)

    def _reanchor_annotations(
        self, tx: DbSession, article_id: str, new_paragraphs: list[str]
    ) -> None:
        """Keep existing annotations aligned when article Markdown is edited."""
        new_plain = [strip_markdown_block(p) for p in new_paragraphs]
        if not new_plain:
            tx.execute(
                "DELETE FROM editorial_annotations WHERE article_id = ?",
                (article_id,),
            )
            return

        ann_rows = tx.execute(
            """
            SELECT id, paragraph_index, start_offset, end_offset, quote_text
            FROM editorial_annotations
            WHERE article_id = ?
            """,
            (article_id,),
        ).fetchall()

        for row in ann_rows:
            ann_id = str(row["id"])
            old_p = int(row["paragraph_index"])
            old_s = int(row["start_offset"])
            old_e = int(row["end_offset"])
            quote = str(row["quote_text"] or "")

            if (
                0 <= old_p < len(new_plain)
                and 0 <= old_s < old_e <= len(new_plain[old_p])
                and new_plain[old_p][old_s:old_e] == quote
            ):
                continue

            matched: tuple[int, int] | None = None
            if quote:
                ordered_indices = sorted(
                    range(len(new_plain)), key=lambda idx: (abs(idx - old_p), idx)
                )
                for idx in ordered_indices:
                    pos = new_plain[idx].find(quote)
                    if pos != -1:
                        matched = (idx, pos)
                        break
                if matched is None:
                    q_lower = quote.lower()
                    for idx in ordered_indices:
                        pos = new_plain[idx].lower().find(q_lower)
                        if pos != -1:
                            matched = (idx, pos)
                            break

            if matched is not None:
                new_p, new_s = matched
                new_e = new_s + len(quote)
                new_quote = new_plain[new_p][new_s:new_e]
            else:
                new_p = max(0, min(old_p, len(new_plain) - 1))
                p_text = new_plain[new_p]
                if not p_text:
                    tx.execute(
                        "DELETE FROM editorial_annotations WHERE id = ?",
                        (ann_id,),
                    )
                    continue
                new_s = max(0, min(old_s, len(p_text) - 1))
                new_e = max(new_s + 1, min(old_e, len(p_text)))
                new_quote = p_text[new_s:new_e]

            tx.execute(
                """
                UPDATE editorial_annotations
                SET paragraph_index = ?, start_offset = ?, end_offset = ?, quote_text = ?
                WHERE id = ?
                """,
                (new_p, new_s, new_e, new_quote, ann_id),
            )

    def delete_article(self, article_id: str) -> bool:
        """Delete an editorial article (cascading its annotations). Returns True if deleted."""
        cur = self._db.execute(
            "DELETE FROM editorial_articles WHERE id = ?",
            (article_id,),
        )
        return cur.rowcount > 0

    def create_annotation(
        self,
        payload: CreateAnnotationRequest,
        *,
        user_id: str = LEGACY_USER_ID,
        now_utc: datetime | None = None,
    ) -> EditorialAnnotation:
        """Validate article visibility + offset bounds and persist a per-user annotation.

        Raises ``KeyError`` if the target article does not exist or is invisible to ``user_id``,
        and ``ValueError`` if ``paragraph_index`` or ``[start_offset, end_offset)`` is invalid.
        """
        now_dt = now_utc or datetime.now(UTC)
        ts = _to_iso_utc(now_dt)
        ann_id = f"ann_{uuid4().hex[:16]}"

        with self._db.transaction() as tx:
            art_row = tx.execute(
                "SELECT paragraphs_json FROM editorial_articles "
                "WHERE id = ? AND (owner_user_id IS NULL OR owner_user_id = ?)",
                (payload.article_id, user_id),
            ).fetchone()
            if art_row is None:
                raise KeyError(f"Editorial article {payload.article_id!r} not found")

            paragraphs: list[str] = json.loads(str(art_row["paragraphs_json"] or "[]"))
            if payload.paragraph_index < 0 or payload.paragraph_index >= len(paragraphs):
                raise ValueError(
                    f"paragraph_index {payload.paragraph_index} out of bounds "
                    f"(0..{max(0, len(paragraphs) - 1)})"
                )

            paragraph_text = strip_markdown_block(paragraphs[payload.paragraph_index])
            if (
                payload.start_offset < 0
                or payload.end_offset <= payload.start_offset
                or payload.end_offset > len(paragraph_text)
            ):
                raise ValueError(
                    f"Offsets [{payload.start_offset}, {payload.end_offset}) out of bounds "
                    f"for paragraph length {len(paragraph_text)}"
                )

            quote = payload.quote_text or paragraph_text[payload.start_offset : payload.end_offset]
            tx.execute(
                """
                INSERT INTO editorial_annotations (
                    id, article_id, paragraph_index, start_offset, end_offset,
                    quote_text, note_type, theme_id, note_body, created_at, updated_at,
                    user_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ann_id,
                    payload.article_id,
                    payload.paragraph_index,
                    payload.start_offset,
                    payload.end_offset,
                    quote,
                    payload.note_type,
                    payload.theme_id,
                    payload.note_body,
                    ts,
                    ts,
                    user_id,
                ),
            )

        dt = _from_iso_utc(ts)
        return EditorialAnnotation(
            id=ann_id,
            article_id=payload.article_id,
            paragraph_index=payload.paragraph_index,
            start_offset=payload.start_offset,
            end_offset=payload.end_offset,
            quote_text=quote,
            note_type=payload.note_type,
            theme_id=payload.theme_id,
            note_body=payload.note_body or "",
            created_at=dt,
            updated_at=dt,
        )

    def update_annotation(
        self,
        annotation_id: str,
        payload: PatchAnnotationRequest,
        *,
        user_id: str = LEGACY_USER_ID,
        now_utc: datetime | None = None,
    ) -> EditorialAnnotation | None:
        """Update a user's annotation (note_type, theme_id, or note_body) in 1 RTT."""
        fields_set = payload.model_fields_set
        updates: list[str] = []
        params: list[object] = []

        if "note_type" in fields_set and payload.note_type is not None:
            updates.append("note_type = ?")
            params.append(payload.note_type)
        if "theme_id" in fields_set:
            updates.append("theme_id = ?")
            params.append(payload.theme_id)
        if "note_body" in fields_set and payload.note_body is not None:
            updates.append("note_body = ?")
            params.append(payload.note_body)

        if updates:
            updates.append("updated_at = ?")
            params.append(_to_iso_utc(now_utc or datetime.now(UTC)))
            row = self._db.execute(
                f"""
                UPDATE editorial_annotations
                SET {', '.join(updates)}
                WHERE id = ? AND user_id = ?
                RETURNING id, article_id, paragraph_index, start_offset, end_offset,
                          quote_text, note_type, theme_id, note_body, created_at, updated_at
                """,
                [*params, annotation_id, user_id],
            ).fetchone()
        else:
            row = self._db.execute(
                """
                SELECT id, article_id, paragraph_index, start_offset, end_offset,
                       quote_text, note_type, theme_id, note_body, created_at, updated_at
                FROM editorial_annotations
                WHERE id = ? AND user_id = ?
                """,
                (annotation_id, user_id),
            ).fetchone()

        if row is None:
            return None
        return _row_to_annotation(row)

    def delete_annotation(
        self, annotation_id: str, *, user_id: str = LEGACY_USER_ID
    ) -> bool:
        """Delete a user's annotation by ID. Returns True if a row was removed."""
        cur = self._db.execute(
            "DELETE FROM editorial_annotations WHERE id = ? AND user_id = ?",
            (annotation_id, user_id),
        )
        return cur.rowcount > 0

    def list_annotations(
        self,
        *,
        user_id: str = LEGACY_USER_ID,
        article_id: str | None = None,
        theme: str | None = None,
        note_type: str | None = None,
        q: str | None = None,
    ) -> list[NotebookAnnotationItem]:
        """List annotations owned by ``user_id`` joined with parent article metadata."""
        clauses: list[str] = [
            "n.user_id = ?",
            "(a.owner_user_id IS NULL OR a.owner_user_id = ?)",
        ]
        params: list[object] = [user_id, user_id]

        if article_id:
            clauses.append("n.article_id = ?")
            params.append(article_id)
        if theme:
            clauses.append("n.theme_id = ?")
            params.append(theme)
        if note_type:
            clauses.append("n.note_type = ?")
            params.append(note_type)
        if q and q.strip():
            like_val = f"%{_escape_like(q.strip().lower())}%"
            clauses.append(
                "(LOWER(n.quote_text) LIKE ? ESCAPE '\\' "
                "OR LOWER(n.note_body) LIKE ? ESCAPE '\\' "
                "OR LOWER(a.title) LIKE ? ESCAPE '\\' "
                "OR LOWER(a.source_name) LIKE ? ESCAPE '\\')"
            )
            params.extend([like_val, like_val, like_val, like_val])

        where_sql = f"WHERE {' AND '.join(clauses)}"

        rows = self._db.execute(
            f"""
            SELECT n.id, n.article_id, n.paragraph_index, n.start_offset, n.end_offset,
                   n.quote_text, n.note_type, n.theme_id, n.note_body,
                   n.created_at, n.updated_at,
                   a.title AS article_title, a.source_name, a.scope,
                   a.published_at, a.url AS article_url
            FROM editorial_annotations n
            JOIN editorial_articles a ON a.id = n.article_id
            {where_sql}
            ORDER BY n.created_at DESC, n.paragraph_index ASC, n.start_offset ASC
            """,
            params,
        ).fetchall()

        return [
            NotebookAnnotationItem(
                id=str(row["id"]),
                article_id=str(row["article_id"]),
                paragraph_index=int(row["paragraph_index"]),
                start_offset=int(row["start_offset"]),
                end_offset=int(row["end_offset"]),
                quote_text=str(row["quote_text"]),
                note_type=row["note_type"],
                theme_id=row["theme_id"],
                note_body=str(row["note_body"] or ""),
                created_at=_from_iso_utc(str(row["created_at"])),
                updated_at=_from_iso_utc(str(row["updated_at"])),
                article_title=str(row["article_title"]),
                source_name=str(row["source_name"]),
                scope=row["scope"],
                published_at=_from_iso_utc(str(row["published_at"])),
                article_url=row["article_url"],
            )
            for row in rows
        ]

    def record_editorial_run(self, record: EditorialSourceRunRecord) -> None:
        """Persist a per-source sync record in editorial_runs."""
        self._db.execute(
            """
            INSERT INTO editorial_runs (
                run_id, source_id, status, articles_found, new_articles,
                latency_ms, error_message, checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (run_id, source_id) DO UPDATE SET
                status = EXCLUDED.status,
                articles_found = EXCLUDED.articles_found,
                new_articles = EXCLUDED.new_articles,
                latency_ms = EXCLUDED.latency_ms,
                error_message = EXCLUDED.error_message,
                checked_at = EXCLUDED.checked_at
            """,
            (
                record.run_id,
                record.source_id,
                record.status,
                record.articles_found,
                record.new_articles,
                record.latency_ms,
                record.error_message,
                _to_iso_utc(record.checked_at),
            ),
        )

    def get_latest_source_runs(self) -> dict[str, EditorialSourceRunRecord]:
        """Return the latest EditorialSourceRunRecord keyed by source_id."""
        rows = self._db.execute(
            """
            SELECT r.run_id, r.source_id, r.status, r.articles_found, r.new_articles,
                   r.latency_ms, r.error_message, r.checked_at
            FROM editorial_runs r
            INNER JOIN (
                SELECT source_id, MAX(checked_at) AS max_checked
                FROM editorial_runs
                GROUP BY source_id
            ) latest
            ON r.source_id = latest.source_id AND r.checked_at = latest.max_checked
            """
        ).fetchall()

        out: dict[str, EditorialSourceRunRecord] = {}
        for row in rows:
            status: SourceStatus = row["status"]
            source_id = str(row["source_id"])
            out[source_id] = EditorialSourceRunRecord(
                run_id=str(row["run_id"]),
                source_id=source_id,
                status=status,
                articles_found=int(row["articles_found"]),
                new_articles=int(row["new_articles"]),
                latency_ms=int(row["latency_ms"]),
                error_message=row["error_message"],
                checked_at=_from_iso_utc(str(row["checked_at"])),
            )
        return out

    def get_last_run_at(self) -> datetime | None:
        """Return the timestamp of the most recent editorial sync run, if any."""
        row = self._db.execute(
            "SELECT MAX(checked_at) AS last_checked FROM editorial_runs"
        ).fetchone()
        if row is None or not row["last_checked"]:
            return None
        return _from_iso_utc(str(row["last_checked"]))

    def upsert_grade(self, article_id: str, grade: EditorialGrade) -> None:
        """Insert or update the BCS grade for an editorial article."""
        with self._db.transaction() as tx:
            _insert_grade_sql(tx, article_id, grade)

    def ensure_heuristic_grades(self) -> int:
        """Backfill heuristic grades for any editorial articles without a grade row."""
        with self._db.transaction() as tx:
            rows = tx.execute(
                """
                SELECT a.id, a.source_id, a.source_name, a.scope, a.title, a.author,
                       a.word_count, a.paragraphs_json, a.themes_json, a.fetched_at
                FROM editorial_articles a
                LEFT JOIN editorial_grades g ON g.article_id = a.id
                WHERE g.article_id IS NULL
                """
            ).fetchall()
            if not rows:
                return 0
            for row in rows:
                paragraphs = json.loads(str(row["paragraphs_json"] or "[]"))
                themes = json.loads(str(row["themes_json"] or "[]"))
                grade = grade_editorial_heuristic(
                    title=str(row["title"]),
                    paragraphs=[strip_markdown_block(p) for p in paragraphs],
                    source_id=str(row["source_id"]),
                    source_name=str(row["source_name"]),
                    scope=row["scope"],
                    author=row["author"],
                    word_count=int(row["word_count"]),
                    themes=themes,
                    now_utc=_from_iso_utc(str(row["fetched_at"])),
                )
                _insert_grade_sql(tx, str(row["id"]), grade)
            return len(rows)

    def list_articles_for_llm_grading(
        self,
        *,
        limit: int = 120,
        force_regrade: bool = False,
    ) -> list[EditorialArticleDetail]:
        """Return full Shared Editorial details requiring LLM grading, newest first."""
        where_clause = (
            "WHERE a.owner_user_id IS NULL"
            if force_regrade
            else (
                "WHERE a.owner_user_id IS NULL "
                "AND (g.article_id IS NULL OR g.grading_source != 'llm')"
            )
        )
        rows = self._db.execute(
            f"""
            SELECT {_ARTICLE_DETAIL_BASE_COLS},
                   0 AS is_read, 0 AS is_bookmarked,
                   {_GRADE_SELECT_COLS}
            FROM editorial_articles a
            LEFT JOIN editorial_grades g ON g.article_id = a.id
            {where_clause}
            ORDER BY a.published_at DESC, a.fetched_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        out: list[EditorialArticleDetail] = []
        for row in rows:
            out.append(
                EditorialArticleDetail(
                    id=str(row["id"]),
                    source_id=str(row["source_id"]),
                    source_name=str(row["source_name"]),
                    scope=row["scope"],
                    language=row["language"],
                    url=row["url"],
                    title=str(row["title"]),
                    author=row["author"],
                    published_at=_from_iso_utc(str(row["published_at"])),
                    fetched_at=_from_iso_utc(str(row["fetched_at"])),
                    word_count=int(row["word_count"]),
                    reading_time_min=int(row["reading_time_min"]),
                    summary=str(row["summary"] or ""),
                    themes=json.loads(str(row["themes_json"] or "[]")),
                    owner_user_id=None,
                    is_personal=False,
                    is_manual=bool(row["is_manual"]),
                    is_read=False,
                    is_bookmarked=False,
                    annotation_count=0,
                    grade=_row_to_grade(row),
                    paragraphs=json.loads(str(row["paragraphs_json"] or "[]")),
                    annotations=[],
                )
            )
        return out

    def get_grading_stats(self) -> tuple[int, int]:
        """Return (llm_graded_count, total_shared_articles_count)."""
        row = self._db.execute(
            """
            SELECT
                COUNT(a.id) AS total_cnt,
                SUM(CASE WHEN g.grading_source = 'llm' THEN 1 ELSE 0 END) AS llm_cnt
            FROM editorial_articles a
            LEFT JOIN editorial_grades g ON g.article_id = a.id
            WHERE a.owner_user_id IS NULL
            """
        ).fetchone()
        if row is None:
            return (0, 0)
        return (int(row["llm_cnt"] or 0), int(row["total_cnt"] or 0))

    def set_model_cooldown(
        self,
        model: str,
        cooldown_until: datetime,
        reason: str,
        now_utc: datetime | None = None,
    ) -> None:
        """Record a temporary cooldown for a rate-limited or unavailable model."""
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        until_iso = _to_iso_utc(cooldown_until)
        self._db.execute(
            """
            INSERT INTO model_cooldowns (model, cooldown_until, reason, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(model) DO UPDATE SET
                cooldown_until = EXCLUDED.cooldown_until,
                reason = EXCLUDED.reason,
                updated_at = EXCLUDED.updated_at
            """,
            (model, until_iso, reason, now_iso),
        )

    def is_model_in_cooldown(self, model: str, now_utc: datetime | None = None) -> bool:
        """Return True if model currently has an active cooldown past now_utc."""
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        row = self._db.execute(
            "SELECT cooldown_until FROM model_cooldowns WHERE model = ?",
            (model,),
        ).fetchone()
        if row is None:
            return False
        return str(row["cooldown_until"]) > now_iso

    def get_active_cooldowns(
        self, now_utc: datetime | None = None
    ) -> dict[str, tuple[datetime, str]]:
        """Return active model cooldowns mapping model -> (cooldown_until, reason)."""
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        rows = self._db.execute(
            """
            SELECT model, cooldown_until, reason FROM model_cooldowns
            WHERE cooldown_until > ?
            """,
            (now_iso,),
        ).fetchall()
        return {
            str(row["model"]): (_from_iso_utc(str(row["cooldown_until"])), str(row["reason"]))
            for row in rows
        }

    def clear_expired_cooldowns(self, now_utc: datetime | None = None) -> int:
        """Delete expired cooldown records and return count removed."""
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        cur = self._db.execute(
            "DELETE FROM model_cooldowns WHERE cooldown_until <= ?",
            (now_iso,),
        )
        return cur.rowcount

    def get_active_model_cooldowns(self, now_utc: datetime | None = None) -> set[str]:
        """Compatibility wrapper returning model names whose cooldown has not yet expired."""
        return set(self.get_active_cooldowns(now_utc=now_utc))
