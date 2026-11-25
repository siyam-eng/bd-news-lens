"""SQLite WAL persistence layer for articles, embeddings, LLM cache, and source health."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from bdnews.models import ClusterAnalysisItem, NormalizedArticle, SourceRunRecord

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS articles (
    id              TEXT PRIMARY KEY,
    source_id       TEXT NOT NULL,
    org_group       TEXT NOT NULL,
    language        TEXT NOT NULL CHECK (language IN ('bn', 'en')),
    url             TEXT NOT NULL UNIQUE,
    title           TEXT NOT NULL,
    snippet         TEXT NOT NULL DEFAULT '',
    section         TEXT,
    homepage_rank   INTEGER,
    published_at    TEXT NOT NULL,
    fetched_at      TEXT NOT NULL,
    last_seen_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_source ON articles(source_id, published_at DESC);

CREATE TABLE IF NOT EXISTS embeddings (
    article_id      TEXT NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    model           TEXT NOT NULL,
    dims            INTEGER NOT NULL,
    vector          BLOB NOT NULL,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (article_id, model)
);

CREATE TABLE IF NOT EXISTS cluster_analyses (
    cache_key       TEXT PRIMARY KEY,
    model           TEXT NOT NULL,
    cluster_hash    TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cluster_analyses_hash ON cluster_analyses(cluster_hash);

CREATE TABLE IF NOT EXISTS model_cooldowns (
    model           TEXT PRIMARY KEY,
    cooldown_until  TEXT NOT NULL,
    reason          TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_runs (
    run_id          TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    status          TEXT NOT NULL,
    articles_found  INTEGER NOT NULL DEFAULT 0,
    new_articles    INTEGER NOT NULL DEFAULT 0,
    etag            TEXT,
    last_modified   TEXT,
    latency_ms      INTEGER NOT NULL DEFAULT 0,
    error_message   TEXT,
    checked_at      TEXT NOT NULL,
    PRIMARY KEY (run_id, source_id)
);
"""


def _to_iso_utc(dt: datetime) -> str:
    aware = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return aware.strftime("%Y-%m-%dT%H:%M:%SZ")


def _from_iso_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _analysis_cache_key(model: str, cluster_hash: str) -> str:
    return hashlib.sha256(f"{model}|{cluster_hash}".encode()).hexdigest()


class NewsStore:
    """Thread-safe SQLite WAL store for BD News Lens."""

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
            self._migrate_embeddings_pk()
            self._conn.commit()

    def _migrate_embeddings_pk(self) -> None:
        info = self._conn.execute("PRAGMA table_info(embeddings)").fetchall()
        pk_cols = [row["name"] for row in sorted(info, key=lambda r: r["pk"]) if row["pk"] > 0]
        if pk_cols != ["article_id"]:
            return
        self._conn.execute(
            """
            CREATE TABLE embeddings_v2 (
                article_id  TEXT NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
                model       TEXT NOT NULL,
                dims        INTEGER NOT NULL,
                vector      BLOB NOT NULL,
                created_at  TEXT NOT NULL,
                PRIMARY KEY (article_id, model)
            )
            """
        )
        self._conn.execute(
            """
            INSERT INTO embeddings_v2 (article_id, model, dims, vector, created_at)
            SELECT article_id, model, dims, vector, created_at FROM embeddings
            """
        )
        self._conn.execute("DROP TABLE embeddings")
        self._conn.execute("ALTER TABLE embeddings_v2 RENAME TO embeddings")

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def __enter__(self) -> NewsStore:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def upsert_articles(self, articles: Sequence[NormalizedArticle]) -> tuple[int, int]:
        """Insert or update normalized articles; returns (processed, newly_inserted)."""
        if not articles:
            return (0, 0)

        processed = 0
        newly_inserted = 0

        with self._lock:
            for article in articles:
                processed += 1
                last_seen = _to_iso_utc(article.last_seen_at or article.fetched_at)
                published = _to_iso_utc(article.published_at)
                fetched = _to_iso_utc(article.fetched_at)

                existing = self._conn.execute(
                    "SELECT id, snippet, homepage_rank FROM articles WHERE id = ? OR url = ?",
                    (article.id, article.url),
                ).fetchone()

                if existing is None:
                    self._conn.execute(
                        """
                        INSERT INTO articles (
                            id, source_id, org_group, language, url, title, snippet,
                            section, homepage_rank, published_at, fetched_at, last_seen_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            article.id,
                            article.source_id,
                            article.org_group,
                            article.language,
                            article.url,
                            article.title,
                            article.snippet,
                            article.section,
                            article.homepage_rank,
                            published,
                            fetched,
                            last_seen,
                        ),
                    )
                    newly_inserted += 1
                else:
                    old_rank = existing["homepage_rank"]
                    new_rank = article.homepage_rank
                    if old_rank is None:
                        best_rank = new_rank
                    elif new_rank is None:
                        best_rank = old_rank
                    else:
                        best_rank = min(old_rank, new_rank)

                    old_snippet = existing["snippet"] or ""
                    best_snippet = (
                        article.snippet
                        if len(article.snippet) > len(old_snippet)
                        else old_snippet
                    )

                    self._conn.execute(
                        """
                        UPDATE articles
                        SET title = ?,
                            snippet = ?,
                            section = COALESCE(?, section),
                            homepage_rank = ?,
                            last_seen_at = ?
                        WHERE id = ?
                        """,
                        (
                            article.title,
                            best_snippet,
                            article.section,
                            best_rank,
                            last_seen,
                            existing["id"],
                        ),
                    )
            self._conn.commit()

        return (processed, newly_inserted)

    def get_snippets_by_ids(self, article_ids: Sequence[str]) -> dict[str, str]:
        """Return existing non-empty snippets stored for the given article IDs."""
        if not article_ids:
            return {}
        placeholders = ",".join("?" for _ in article_ids)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id, snippet FROM articles WHERE id IN ({placeholders})",
                list(article_ids),
            ).fetchall()
        return {row["id"]: row["snippet"] for row in rows if row["snippet"]}

    def get_active_articles(
        self, window_hours: int, now_utc: datetime
    ) -> list[NormalizedArticle]:
        """Return articles published within the rolling window_hours before now_utc."""
        cutoff = _to_iso_utc(
            (now_utc.astimezone(UTC) if now_utc.tzinfo else now_utc.replace(tzinfo=UTC))
            - timedelta(hours=window_hours)
        )
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, source_id, org_group, language, url, title, snippet,
                       section, homepage_rank, published_at, fetched_at, last_seen_at
                FROM articles
                WHERE published_at >= ?
                ORDER BY published_at DESC
                """,
                (cutoff,),
            ).fetchall()

        return [
            NormalizedArticle(
                id=row["id"],
                source_id=row["source_id"],
                org_group=row["org_group"],
                language=row["language"],
                url=row["url"],
                title=row["title"],
                snippet=row["snippet"],
                section=row["section"],
                homepage_rank=row["homepage_rank"],
                published_at=_from_iso_utc(row["published_at"]),
                fetched_at=_from_iso_utc(row["fetched_at"]),
                last_seen_at=_from_iso_utc(row["last_seen_at"]),
            )
            for row in rows
        ]

    def get_missing_embedding_ids(self, article_ids: Sequence[str], model: str) -> list[str]:
        """Return article IDs that do not yet have a cached vector for model."""
        if not article_ids:
            return []

        placeholders = ",".join("?" for _ in article_ids)
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT article_id FROM embeddings
                WHERE model = ? AND article_id IN ({placeholders})
                """,
                [model, *article_ids],
            ).fetchall()

        cached = {row["article_id"] for row in rows}
        return [aid for aid in article_ids if aid not in cached]

    def save_embeddings(
        self,
        vectors: dict[str, np.ndarray],
        model: str,
        now_utc: datetime | None = None,
    ) -> None:
        """Persist float32 L2-normalized embedding blobs into SQLite."""
        if not vectors:
            return

        created_at = _to_iso_utc(now_utc or datetime.now(UTC))
        with self._lock:
            for article_id, vec in vectors.items():
                arr = np.asarray(vec, dtype="<f4").ravel()
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO embeddings (article_id, model, dims, vector, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (article_id, model, int(arr.shape[0]), arr.tobytes(), created_at),
                )
            self._conn.commit()

    def load_embeddings(self, article_ids: Sequence[str], model: str) -> dict[str, np.ndarray]:
        """Load cached embedding vectors for the given article IDs and model."""
        if not article_ids:
            return {}

        placeholders = ",".join("?" for _ in article_ids)
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT article_id, dims, vector FROM embeddings
                WHERE model = ? AND article_id IN ({placeholders})
                """,
                [model, *article_ids],
            ).fetchall()

        result: dict[str, np.ndarray] = {}
        for row in rows:
            vec = np.frombuffer(row["vector"], dtype="<f4").copy()
            if vec.shape[0] == row["dims"]:
                result[row["article_id"]] = vec
        return result

    def get_cluster_analysis(self, model: str, cluster_hash: str) -> ClusterAnalysisItem | None:
        """Look up cached structured Gemini analysis for (model, cluster_hash)."""
        key = _analysis_cache_key(model, cluster_hash)
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM cluster_analyses WHERE cache_key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        return ClusterAnalysisItem.model_validate_json(row["payload_json"])

    def save_cluster_analysis(
        self,
        model: str,
        cluster_hash: str,
        item: ClusterAnalysisItem,
        now_utc: datetime | None = None,
    ) -> None:
        """Store validated Gemini cluster analysis payload keyed by model and cluster_hash."""
        key = _analysis_cache_key(model, cluster_hash)
        created_at = _to_iso_utc(now_utc or datetime.now(UTC))
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO cluster_analyses (
                    cache_key, model, cluster_hash, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (key, model, cluster_hash, item.model_dump_json(), created_at),
            )
            self._conn.commit()

    def get_best_cluster_analysis(
        self,
        cluster_hash: str,
        preferred_models: Sequence[str],
    ) -> tuple[str, ClusterAnalysisItem] | None:
        """Return (model, item) for cluster_hash honoring preferred model priority order."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT model, payload_json, created_at FROM cluster_analyses
                WHERE cluster_hash = ?
                ORDER BY created_at DESC
                """,
                (cluster_hash,),
            ).fetchall()
        if not rows:
            return None

        by_model = {row["model"]: row["payload_json"] for row in rows}
        for model in preferred_models:
            if model in by_model:
                return (model, ClusterAnalysisItem.model_validate_json(by_model[model]))
        first = rows[0]
        return (first["model"], ClusterAnalysisItem.model_validate_json(first["payload_json"]))

    def set_model_cooldown(
        self,
        model: str,
        cooldown_until: datetime,
        reason: str,
        now_utc: datetime | None = None,
    ) -> None:
        """Record a persistent cooldown deadline for a rate-limited or unavailable model."""
        updated = _to_iso_utc(now_utc or datetime.now(UTC))
        until = _to_iso_utc(cooldown_until)
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO model_cooldowns (model, cooldown_until, reason, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (model, until, reason, updated),
            )
            self._conn.commit()

    def is_model_in_cooldown(self, model: str, now_utc: datetime | None = None) -> bool:
        """Return True if model currently has an active cooldown past now_utc."""
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        with self._lock:
            row = self._conn.execute(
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
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT model, cooldown_until, reason FROM model_cooldowns
                WHERE cooldown_until > ?
                """,
                (now_iso,),
            ).fetchall()
        return {
            row["model"]: (_from_iso_utc(row["cooldown_until"]), row["reason"])
            for row in rows
        }

    def clear_expired_cooldowns(self, now_utc: datetime | None = None) -> int:
        """Delete expired cooldown records and return count removed."""
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM model_cooldowns WHERE cooldown_until <= ?",
                (now_iso,),
            )
            self._conn.commit()
        return cur.rowcount

    def get_last_http_validators(self, source_id: str) -> tuple[str | None, str | None]:
        """Return latest stored (etag, last_modified) for conditional HTTP requests."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT etag, last_modified FROM source_runs
                WHERE source_id = ? AND (etag IS NOT NULL OR last_modified IS NOT NULL)
                ORDER BY checked_at DESC
                LIMIT 1
                """,
                (source_id,),
            ).fetchone()
        if row is None:
            return (None, None)
        return (row["etag"], row["last_modified"])

    def record_source_run(self, record: SourceRunRecord) -> None:
        """Persist a single portal health & validator record for a run."""
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO source_runs (
                    run_id, source_id, status, articles_found, new_articles,
                    etag, last_modified, latency_ms, error_message, checked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.run_id,
                    record.source_id,
                    record.status,
                    record.articles_found,
                    record.new_articles,
                    record.etag,
                    record.last_modified,
                    record.latency_ms,
                    record.error_message,
                    _to_iso_utc(record.checked_at),
                ),
            )
            self._conn.commit()

    def prune_old_data(
        self,
        now_utc: datetime,
        article_days: int = 7,
        analysis_days: int = 14,
        keep_runs: int = 100,
    ) -> dict[str, int]:
        """Prune expired articles/embeddings, LLM analyses, and old source_run batches."""
        aware_now = (
            now_utc.astimezone(UTC) if now_utc.tzinfo is not None else now_utc.replace(tzinfo=UTC)
        )
        article_cutoff = _to_iso_utc(aware_now - timedelta(days=article_days))
        analysis_cutoff = _to_iso_utc(aware_now - timedelta(days=analysis_days))

        now_iso = _to_iso_utc(aware_now)
        with self._lock:
            cur_articles = self._conn.execute(
                "DELETE FROM articles WHERE published_at < ?",
                (article_cutoff,),
            )
            cur_analyses = self._conn.execute(
                "DELETE FROM cluster_analyses WHERE created_at < ?",
                (analysis_cutoff,),
            )
            cur_runs = self._conn.execute(
                """
                DELETE FROM source_runs
                WHERE run_id NOT IN (
                    SELECT run_id FROM source_runs
                    GROUP BY run_id
                    ORDER BY MAX(checked_at) DESC
                    LIMIT ?
                )
                """,
                (keep_runs,),
            )
            cur_cooldowns = self._conn.execute(
                "DELETE FROM model_cooldowns WHERE cooldown_until <= ?",
                (now_iso,),
            )
            self._conn.commit()

        return {
            "articles_deleted": cur_articles.rowcount,
            "analyses_deleted": cur_analyses.rowcount,
            "source_runs_deleted": cur_runs.rowcount,
            "cooldowns_deleted": cur_cooldowns.rowcount,
        }
