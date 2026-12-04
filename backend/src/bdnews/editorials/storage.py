"""SQLite WAL persistence layer for BCS Editorial Reader & Essay Annotation Studio."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from bdnews.config import Language
from bdnews.editorials.config import EditorialScope
from bdnews.editorials.extractor import strip_markdown_block
from bdnews.editorials.grader import grade_editorial_heuristic
from bdnews.editorials.models import (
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
)
from bdnews.models import SourceStatus

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS editorial_articles (
    id               TEXT PRIMARY KEY,
    source_id        TEXT NOT NULL,
    source_name      TEXT NOT NULL,
    scope            TEXT NOT NULL CHECK (scope IN ('bangladesh', 'international')),
    language         TEXT NOT NULL CHECK (language IN ('bn', 'en')),
    url              TEXT UNIQUE,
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
    is_bookmarked    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ed_articles_published
    ON editorial_articles(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_ed_articles_scope
    ON editorial_articles(scope, published_at DESC);
CREATE INDEX IF NOT EXISTS idx_ed_articles_source
    ON editorial_articles(source_id, published_at DESC);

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
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ed_ann_article
    ON editorial_annotations(article_id, paragraph_index, start_offset);
CREATE INDEX IF NOT EXISTS idx_ed_ann_theme
    ON editorial_annotations(theme_id);
CREATE INDEX IF NOT EXISTS idx_ed_ann_type
    ON editorial_annotations(note_type);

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
);
CREATE INDEX IF NOT EXISTS idx_ed_runs_source
    ON editorial_runs(source_id, checked_at DESC);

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
);
CREATE INDEX IF NOT EXISTS idx_ed_grades_score
    ON editorial_grades(total_score DESC);
CREATE INDEX IF NOT EXISTS idx_ed_grades_tier
    ON editorial_grades(priority_tier, total_score DESC);

CREATE TABLE IF NOT EXISTS editorial_model_cooldowns (
    model           TEXT PRIMARY KEY,
    cooldown_until  TEXT NOT NULL,
    reason          TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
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


def _to_iso_utc(dt: datetime) -> str:
    aware = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return aware.strftime("%Y-%m-%dT%H:%M:%SZ")


def _from_iso_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _row_to_annotation(row: sqlite3.Row) -> EditorialAnnotation:
    return EditorialAnnotation(
        id=row["id"],
        article_id=row["article_id"],
        paragraph_index=int(row["paragraph_index"]),
        start_offset=int(row["start_offset"]),
        end_offset=int(row["end_offset"]),
        quote_text=row["quote_text"],
        note_type=row["note_type"],
        theme_id=row["theme_id"],
        note_body=row["note_body"] or "",
        created_at=_from_iso_utc(row["created_at"]),
        updated_at=_from_iso_utc(row["updated_at"]),
    )


def _row_to_grade(row: sqlite3.Row) -> EditorialGrade | None:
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
        bcs_papers=json.loads(row["grade_bcs_papers_json"] or "[]"),
        verdict=row["grade_verdict"] or "",
        grading_source=row["grade_grading_source"] or "heuristic",
        grading_model=row["grade_grading_model"],
        graded_at=_from_iso_utc(row["grade_graded_at"]),
    )


def _row_to_summary(row: sqlite3.Row) -> EditorialArticleSummary:
    return EditorialArticleSummary(
        id=row["id"],
        source_id=row["source_id"],
        source_name=row["source_name"],
        scope=row["scope"],
        language=row["language"],
        url=row["url"],
        title=row["title"],
        author=row["author"],
        published_at=_from_iso_utc(row["published_at"]),
        fetched_at=_from_iso_utc(row["fetched_at"]),
        word_count=int(row["word_count"]),
        reading_time_min=int(row["reading_time_min"]),
        summary=row["summary"] or "",
        themes=json.loads(row["themes_json"] or "[]"),
        is_manual=bool(row["is_manual"]),
        is_read=bool(row["is_read"]),
        is_bookmarked=bool(row["is_bookmarked"]),
        annotation_count=int(row["annotation_count"]),
        grade=_row_to_grade(row),
    )


def _insert_grade_sql(
    conn: sqlite3.Connection, article_id: str, grade: EditorialGrade
) -> None:
    conn.execute(
        """
        INSERT INTO editorial_grades (
            article_id, total_score, priority_tier, relevance_score,
            bd_relevance, global_influence, analytical_depth_score,
            author_authority_score, essay_craft_score, author_type, author_bio,
            analytical_mode, bcs_papers_json, verdict, grading_source,
            grading_model, graded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(article_id) DO UPDATE SET
            total_score = excluded.total_score,
            priority_tier = excluded.priority_tier,
            relevance_score = excluded.relevance_score,
            bd_relevance = excluded.bd_relevance,
            global_influence = excluded.global_influence,
            analytical_depth_score = excluded.analytical_depth_score,
            author_authority_score = excluded.author_authority_score,
            essay_craft_score = excluded.essay_craft_score,
            author_type = excluded.author_type,
            author_bio = excluded.author_bio,
            analytical_mode = excluded.analytical_mode,
            bcs_papers_json = excluded.bcs_papers_json,
            verdict = excluded.verdict,
            grading_source = excluded.grading_source,
            grading_model = excluded.grading_model,
            graded_at = excluded.graded_at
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
    """Thread-safe SQLite WAL store for editorials, annotations, and source sync runs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.execute("PRAGMA busy_timeout=5000;")
            self._conn.executescript(_SCHEMA_SQL)
            self._conn.commit()
        self.ensure_heuristic_grades()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def __enter__(self) -> EditorialStore:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def existing_urls(self) -> set[str]:
        """Return all canonical URLs currently persisted in editorial_articles."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT url FROM editorial_articles WHERE url IS NOT NULL"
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
    ) -> tuple[str, bool]:
        """Insert a scraped/imported article if its URL/ID does not already exist.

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

        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM editorial_articles WHERE url = ? OR id = ?",
                (url, article_id),
            ).fetchone()
            if existing is not None:
                return (str(existing["id"]), False)

            self._conn.execute(
                """
                INSERT INTO editorial_articles (
                    id, source_id, source_name, scope, language, url, title, author,
                    published_at, fetched_at, word_count, reading_time_min, summary,
                    paragraphs_json, themes_json, is_manual, is_read, is_bookmarked
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0)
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
                    1 if is_manual else 0,
                ),
            )
            _insert_grade_sql(self._conn, article_id, heuristic_grade)
            self._conn.commit()
        return (article_id, True)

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
    ) -> EditorialArticleDetail:
        """Persist a manually submitted editorial and return its full detail view."""
        article_id = f"manual_{uuid4().hex[:16]}"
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

        with self._lock:
            if url is not None:
                existing = self._conn.execute(
                    "SELECT id FROM editorial_articles WHERE url = ?",
                    (url,),
                ).fetchone()
                if existing is not None:
                    raise ValueError(f"Editorial with URL {url!r} already exists")

            self._conn.execute(
                """
                INSERT INTO editorial_articles (
                    id, source_id, source_name, scope, language, url, title, author,
                    published_at, fetched_at, word_count, reading_time_min, summary,
                    paragraphs_json, themes_json, is_manual, is_read, is_bookmarked
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0)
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
                ),
            )
            _insert_grade_sql(self._conn, article_id, heuristic_grade)
            self._conn.commit()

        detail = self.get_article(article_id)
        assert detail is not None
        return detail

    def list_articles(
        self,
        *,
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
        """Query editorial summaries matching filters & sort order with total count."""
        clauses: list[str] = []
        params: list[object] = []

        if scope is not None:
            clauses.append("a.scope = ?")
            params.append(scope)
        if source_id:
            clauses.append("a.source_id = ?")
            params.append(source_id)
        if theme:
            clauses.append(
                "EXISTS (SELECT 1 FROM json_each(a.themes_json) WHERE value = ?)"
            )
            params.append(theme)
        if bookmarked is True:
            clauses.append("a.is_bookmarked = 1")
        elif bookmarked is False:
            clauses.append("a.is_bookmarked = 0")
        if unread is True:
            clauses.append("a.is_read = 0")
        elif unread is False:
            clauses.append("a.is_read = 1")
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
            clauses.append(
                "EXISTS (SELECT 1 FROM json_each(g.bcs_papers_json) WHERE value = ?)"
            )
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

        with self._lock:
            total_row = self._conn.execute(
                f"""
                SELECT COUNT(*) AS cnt
                FROM editorial_articles a
                LEFT JOIN editorial_grades g ON g.article_id = a.id
                {where_sql}
                """,
                params,
            ).fetchone()
            total = int(total_row["cnt"]) if total_row else 0

            rows = self._conn.execute(
                f"""
                SELECT a.id, a.source_id, a.source_name, a.scope, a.language, a.url,
                       a.title, a.author, a.published_at, a.fetched_at, a.word_count,
                       a.reading_time_min, a.summary, a.themes_json, a.is_manual,
                       a.is_read, a.is_bookmarked, COUNT(n.id) AS annotation_count,
                       {_GRADE_SELECT_COLS}
                FROM editorial_articles a
                LEFT JOIN editorial_annotations n ON n.article_id = a.id
                LEFT JOIN editorial_grades g ON g.article_id = a.id
                {where_sql}
                GROUP BY a.id
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()

        return (total, [_row_to_summary(row) for row in rows])

    def get_article(self, article_id: str) -> EditorialArticleDetail | None:
        """Return a single editorial article with paragraphs, grade, and inline annotations."""
        with self._lock:
            row = self._conn.execute(
                f"""
                SELECT a.id, a.source_id, a.source_name, a.scope, a.language, a.url,
                       a.title, a.author, a.published_at, a.fetched_at, a.word_count,
                       a.reading_time_min, a.summary, a.paragraphs_json, a.themes_json,
                       a.is_manual, a.is_read, a.is_bookmarked,
                       {_GRADE_SELECT_COLS}
                FROM editorial_articles a
                LEFT JOIN editorial_grades g ON g.article_id = a.id
                WHERE a.id = ?
                """,
                (article_id,),
            ).fetchone()
            if row is None:
                return None

            ann_rows = self._conn.execute(
                """
                SELECT id, article_id, paragraph_index, start_offset, end_offset,
                       quote_text, note_type, theme_id, note_body, created_at, updated_at
                FROM editorial_annotations
                WHERE article_id = ?
                ORDER BY paragraph_index ASC, start_offset ASC, created_at ASC
                """,
                (article_id,),
            ).fetchall()

        annotations = [_row_to_annotation(r) for r in ann_rows]
        paragraphs = json.loads(row["paragraphs_json"] or "[]")
        return EditorialArticleDetail(
            id=row["id"],
            source_id=row["source_id"],
            source_name=row["source_name"],
            scope=row["scope"],
            language=row["language"],
            url=row["url"],
            title=row["title"],
            author=row["author"],
            published_at=_from_iso_utc(row["published_at"]),
            fetched_at=_from_iso_utc(row["fetched_at"]),
            word_count=int(row["word_count"]),
            reading_time_min=int(row["reading_time_min"]),
            summary=row["summary"] or "",
            themes=json.loads(row["themes_json"] or "[]"),
            is_manual=bool(row["is_manual"]),
            is_read=bool(row["is_read"]),
            is_bookmarked=bool(row["is_bookmarked"]),
            annotation_count=len(annotations),
            grade=_row_to_grade(row),
            paragraphs=paragraphs,
            annotations=annotations,
        )

    def get_article_by_url(self, url: str) -> EditorialArticleDetail | None:
        """Return an editorial detail record by canonical URL."""
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM editorial_articles WHERE url = ?",
                (url,),
            ).fetchone()
        if row is None:
            return None
        return self.get_article(str(row["id"]))

    def update_article(
        self,
        article_id: str,
        *,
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
        """Update flags, themes, title, or Markdown body paragraphs (re-anchoring notes)."""
        updates: list[str] = []
        params: list[object] = []

        if is_read is not None:
            updates.append("is_read = ?")
            params.append(1 if is_read else 0)
        if is_bookmarked is not None:
            updates.append("is_bookmarked = ?")
            params.append(1 if is_bookmarked else 0)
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

        with self._lock:
            exists = self._conn.execute(
                "SELECT 1 FROM editorial_articles WHERE id = ?",
                (article_id,),
            ).fetchone()
            if exists is None:
                return None

            if updates:
                self._conn.execute(
                    f"UPDATE editorial_articles SET {', '.join(updates)} WHERE id = ?",
                    [*params, article_id],
                )

            if paragraphs is not None:
                self._reanchor_annotations(article_id, list(paragraphs))

            if updates or paragraphs is not None:
                self._conn.commit()

        return self.get_article(article_id)

    def _reanchor_annotations(
        self, article_id: str, new_paragraphs: list[str]
    ) -> None:
        """Keep existing annotations aligned when article Markdown is edited."""
        new_plain = [strip_markdown_block(p) for p in new_paragraphs]
        if not new_plain:
            self._conn.execute(
                "DELETE FROM editorial_annotations WHERE article_id = ?",
                (article_id,),
            )
            return

        ann_rows = self._conn.execute(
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
                    self._conn.execute(
                        "DELETE FROM editorial_annotations WHERE id = ?",
                        (ann_id,),
                    )
                    continue
                new_s = max(0, min(old_s, len(p_text) - 1))
                new_e = max(new_s + 1, min(old_e, len(p_text)))
                new_quote = p_text[new_s:new_e]

            self._conn.execute(
                """
                UPDATE editorial_annotations
                SET paragraph_index = ?, start_offset = ?, end_offset = ?, quote_text = ?
                WHERE id = ?
                """,
                (new_p, new_s, new_e, new_quote, ann_id),
            )

    def delete_article(self, article_id: str) -> bool:
        """Delete an editorial article (cascading its annotations). Returns True if deleted."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM editorial_articles WHERE id = ?",
                (article_id,),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def create_annotation(
        self,
        payload: CreateAnnotationRequest,
        *,
        now_utc: datetime | None = None,
    ) -> EditorialAnnotation:
        """Validate paragraph/offset bounds and persist a new annotation.

        Raises ``KeyError`` if the target article does not exist, and ``ValueError``
        if ``paragraph_index`` or ``[start_offset, end_offset)`` is out of bounds.
        """
        ts = _to_iso_utc(now_utc or datetime.now(UTC))
        ann_id = f"ann_{uuid4().hex[:16]}"

        with self._lock:
            art_row = self._conn.execute(
                "SELECT paragraphs_json FROM editorial_articles WHERE id = ?",
                (payload.article_id,),
            ).fetchone()
            if art_row is None:
                raise KeyError(f"Editorial article {payload.article_id!r} not found")

            paragraphs: list[str] = json.loads(art_row["paragraphs_json"] or "[]")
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
            self._conn.execute(
                """
                INSERT INTO editorial_annotations (
                    id, article_id, paragraph_index, start_offset, end_offset,
                    quote_text, note_type, theme_id, note_body, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                ),
            )
            self._conn.commit()

            row = self._conn.execute(
                """
                SELECT id, article_id, paragraph_index, start_offset, end_offset,
                       quote_text, note_type, theme_id, note_body, created_at, updated_at
                FROM editorial_annotations
                WHERE id = ?
                """,
                (ann_id,),
            ).fetchone()

        assert row is not None
        return _row_to_annotation(row)

    def update_annotation(
        self,
        annotation_id: str,
        payload: PatchAnnotationRequest,
        *,
        now_utc: datetime | None = None,
    ) -> EditorialAnnotation | None:
        """Update note_type, theme_id (supporting explicit null), or note_body."""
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

        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM editorial_annotations WHERE id = ?",
                (annotation_id,),
            ).fetchone()
            if existing is None:
                return None

            if updates:
                updates.append("updated_at = ?")
                params.append(_to_iso_utc(now_utc or datetime.now(UTC)))
                self._conn.execute(
                    f"UPDATE editorial_annotations SET {', '.join(updates)} WHERE id = ?",
                    [*params, annotation_id],
                )
                self._conn.commit()

            row = self._conn.execute(
                """
                SELECT id, article_id, paragraph_index, start_offset, end_offset,
                       quote_text, note_type, theme_id, note_body, created_at, updated_at
                FROM editorial_annotations
                WHERE id = ?
                """,
                (annotation_id,),
            ).fetchone()

        assert row is not None
        return _row_to_annotation(row)

    def delete_annotation(self, annotation_id: str) -> bool:
        """Delete an annotation by ID. Returns True if a row was removed."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM editorial_annotations WHERE id = ?",
                (annotation_id,),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def list_annotations(
        self,
        *,
        article_id: str | None = None,
        theme: str | None = None,
        note_type: str | None = None,
        q: str | None = None,
    ) -> list[NotebookAnnotationItem]:
        """List annotations joined with parent article metadata for Notebook & export."""
        clauses: list[str] = []
        params: list[object] = []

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

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._lock:
            rows = self._conn.execute(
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
                id=row["id"],
                article_id=row["article_id"],
                paragraph_index=int(row["paragraph_index"]),
                start_offset=int(row["start_offset"]),
                end_offset=int(row["end_offset"]),
                quote_text=row["quote_text"],
                note_type=row["note_type"],
                theme_id=row["theme_id"],
                note_body=row["note_body"] or "",
                created_at=_from_iso_utc(row["created_at"]),
                updated_at=_from_iso_utc(row["updated_at"]),
                article_title=row["article_title"],
                source_name=row["source_name"],
                scope=row["scope"],
                published_at=_from_iso_utc(row["published_at"]),
                article_url=row["article_url"],
            )
            for row in rows
        ]

    def record_editorial_run(self, record: EditorialSourceRunRecord) -> None:
        """Persist a per-source sync record in editorial_runs."""
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO editorial_runs (
                    run_id, source_id, status, articles_found, new_articles,
                    latency_ms, error_message, checked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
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
            self._conn.commit()

    def get_latest_source_runs(self) -> dict[str, EditorialSourceRunRecord]:
        """Return the latest EditorialSourceRunRecord keyed by source_id."""
        with self._lock:
            rows = self._conn.execute(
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
            out[row["source_id"]] = EditorialSourceRunRecord(
                run_id=row["run_id"],
                source_id=row["source_id"],
                status=status,
                articles_found=int(row["articles_found"]),
                new_articles=int(row["new_articles"]),
                latency_ms=int(row["latency_ms"]),
                error_message=row["error_message"],
                checked_at=_from_iso_utc(row["checked_at"]),
            )
        return out

    def get_last_run_at(self) -> datetime | None:
        """Return the timestamp of the most recent editorial sync run, if any."""
        with self._lock:
            row = self._conn.execute(
                "SELECT MAX(checked_at) AS last_checked FROM editorial_runs"
            ).fetchone()
        if row is None or not row["last_checked"]:
            return None
        return _from_iso_utc(str(row["last_checked"]))

    def upsert_grade(self, article_id: str, grade: EditorialGrade) -> None:
        """Insert or update the BCS grade for an editorial article."""
        with self._lock:
            _insert_grade_sql(self._conn, article_id, grade)
            self._conn.commit()

    def ensure_heuristic_grades(self) -> int:
        """Backfill heuristic grades for any editorial articles without a grade row."""
        with self._lock:
            rows = self._conn.execute(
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
                paragraphs = json.loads(row["paragraphs_json"] or "[]")
                themes = json.loads(row["themes_json"] or "[]")
                grade = grade_editorial_heuristic(
                    title=row["title"],
                    paragraphs=[strip_markdown_block(p) for p in paragraphs],
                    source_id=row["source_id"],
                    source_name=row["source_name"],
                    scope=row["scope"],
                    author=row["author"],
                    word_count=int(row["word_count"]),
                    themes=themes,
                    now_utc=_from_iso_utc(row["fetched_at"]),
                )
                _insert_grade_sql(self._conn, str(row["id"]), grade)
            self._conn.commit()
            return len(rows)

    def list_articles_for_llm_grading(
        self,
        *,
        limit: int = 120,
        force_regrade: bool = False,
    ) -> list[EditorialArticleDetail]:
        """Return full editorial details requiring LLM grading, newest first."""
        where_clause = (
            ""
            if force_regrade
            else "WHERE g.article_id IS NULL OR g.grading_source != 'llm'"
        )
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT a.id, a.source_id, a.source_name, a.scope, a.language, a.url,
                       a.title, a.author, a.published_at, a.fetched_at, a.word_count,
                       a.reading_time_min, a.summary, a.paragraphs_json, a.themes_json,
                       a.is_manual, a.is_read, a.is_bookmarked,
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
                    id=row["id"],
                    source_id=row["source_id"],
                    source_name=row["source_name"],
                    scope=row["scope"],
                    language=row["language"],
                    url=row["url"],
                    title=row["title"],
                    author=row["author"],
                    published_at=_from_iso_utc(row["published_at"]),
                    fetched_at=_from_iso_utc(row["fetched_at"]),
                    word_count=int(row["word_count"]),
                    reading_time_min=int(row["reading_time_min"]),
                    summary=row["summary"] or "",
                    themes=json.loads(row["themes_json"] or "[]"),
                    is_manual=bool(row["is_manual"]),
                    is_read=bool(row["is_read"]),
                    is_bookmarked=bool(row["is_bookmarked"]),
                    annotation_count=0,
                    grade=_row_to_grade(row),
                    paragraphs=json.loads(row["paragraphs_json"] or "[]"),
                    annotations=[],
                )
            )
        return out

    def get_grading_stats(self) -> tuple[int, int]:
        """Return (llm_graded_count, total_articles_count)."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    COUNT(a.id) AS total_cnt,
                    SUM(CASE WHEN g.grading_source = 'llm' THEN 1 ELSE 0 END) AS llm_cnt
                FROM editorial_articles a
                LEFT JOIN editorial_grades g ON g.article_id = a.id
                """
            ).fetchone()
        if row is None:
            return (0, 0)
        return (int(row["llm_cnt"] or 0), int(row["total_cnt"] or 0))

    def get_active_model_cooldowns(self, now_utc: datetime | None = None) -> set[str]:
        """Return model names whose grading cooldown has not yet expired."""
        ref_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        with self._lock:
            rows = self._conn.execute(
                "SELECT model FROM editorial_model_cooldowns WHERE cooldown_until > ?",
                (ref_iso,),
            ).fetchall()
        return {str(row["model"]) for row in rows}

    def set_model_cooldown(
        self,
        model: str,
        cooldown_until: datetime,
        reason: str,
        *,
        now_utc: datetime | None = None,
    ) -> None:
        """Record a temporary cooldown for a rate-limited or unavailable model."""
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        until_iso = _to_iso_utc(cooldown_until)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO editorial_model_cooldowns (model, cooldown_until, reason, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(model) DO UPDATE SET
                    cooldown_until = excluded.cooldown_until,
                    reason = excluded.reason,
                    updated_at = excluded.updated_at
                """,
                (model, until_iso, reason, now_iso),
            )
            self._conn.commit()
