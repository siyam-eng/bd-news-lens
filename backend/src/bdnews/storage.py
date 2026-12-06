"""Database persistence layer for articles, embeddings, LLM cache, and source health."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from bdnews.db import (
    MODEL_COOLDOWN_CONFLICT_UPDATE,
    Database,
    DbBackend,
    TableSpec,
    from_iso_utc,
    resolve_store_target,
    to_iso_utc,
)
from bdnews.models import ClusterAnalysisItem, NormalizedArticle, SourceRunRecord

_to_iso_utc = to_iso_utc
_from_iso_utc = from_iso_utc

_COMMON_TABLES = [
    """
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
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_articles_source ON articles(source_id, published_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS cluster_analyses (
        cache_key       TEXT PRIMARY KEY,
        model           TEXT NOT NULL,
        cluster_hash    TEXT NOT NULL,
        payload_json    TEXT NOT NULL,
        created_at      TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_cluster_analyses_hash ON cluster_analyses(cluster_hash)",
    """
    CREATE TABLE IF NOT EXISTS model_cooldowns (
        model           TEXT PRIMARY KEY,
        cooldown_until  TEXT NOT NULL,
        reason          TEXT NOT NULL,
        updated_at      TEXT NOT NULL
    )
    """,
    """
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
    )
    """,
]

_SQLITE_SCHEMA_STATEMENTS = [
    *_COMMON_TABLES,
    """
    CREATE TABLE IF NOT EXISTS embeddings (
        article_id      TEXT NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
        model           TEXT NOT NULL,
        dims            INTEGER NOT NULL,
        vector          BLOB NOT NULL,
        created_at      TEXT NOT NULL,
        PRIMARY KEY (article_id, model)
    )
    """,
]

_POSTGRES_SCHEMA_STATEMENTS = [
    *_COMMON_TABLES,
    """
    CREATE TABLE IF NOT EXISTS embeddings (
        article_id      TEXT NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
        model           TEXT NOT NULL,
        dims            INTEGER NOT NULL,
        vector          BYTEA NOT NULL,
        created_at      TEXT NOT NULL,
        PRIMARY KEY (article_id, model)
    )
    """,
]

NEWS_TABLE_SPECS: tuple[TableSpec, ...] = (
    TableSpec(
        name="articles",
        columns=(
            "id",
            "source_id",
            "org_group",
            "language",
            "url",
            "title",
            "snippet",
            "section",
            "homepage_rank",
            "published_at",
            "fetched_at",
            "last_seen_at",
        ),
        conflict_cols=("id",),
    ),
    TableSpec(
        name="embeddings",
        columns=("article_id", "model", "dims", "vector", "created_at"),
        conflict_cols=("article_id", "model"),
        byte_cols=frozenset({"vector"}),
    ),
    TableSpec(
        name="cluster_analyses",
        columns=("cache_key", "model", "cluster_hash", "payload_json", "created_at"),
        conflict_cols=("cache_key",),
    ),
    TableSpec(
        name="model_cooldowns",
        columns=("model", "cooldown_until", "reason", "updated_at"),
        conflict_cols=("model",),
        on_conflict_update=MODEL_COOLDOWN_CONFLICT_UPDATE,
    ),
    TableSpec(
        name="source_runs",
        columns=(
            "run_id",
            "source_id",
            "status",
            "articles_found",
            "new_articles",
            "etag",
            "last_modified",
            "latency_ms",
            "error_message",
            "checked_at",
        ),
        conflict_cols=("run_id", "source_id"),
    ),
)


def _analysis_cache_key(model: str, cluster_hash: str) -> str:
    return hashlib.sha256(f"{model}|{cluster_hash}".encode()).hexdigest()


class NewsStore:
    """Thread-safe SQLite / Neon Postgres persistence store for BD News Lens."""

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
        statements = (
            _POSTGRES_SCHEMA_STATEMENTS
            if self._db.backend == "postgres"
            else _SQLITE_SCHEMA_STATEMENTS
        )
        self._db.run_ddl(statements)
        if self._db.backend == "sqlite":
            self._migrate_embeddings_pk()

    @property
    def backend(self) -> DbBackend:
        return self._db.backend

    def ping(self) -> bool:
        """Return True if the backing database responds to a health query."""
        return self._db.ping()

    def _migrate_embeddings_pk(self) -> None:
        with self._db.transaction() as tx:
            info = tx.execute("PRAGMA table_info(embeddings)").fetchall()
            pk_cols = [
                row["name"]
                for row in sorted(info, key=lambda r: int(r["pk"]))
                if int(row["pk"]) > 0
            ]
            if pk_cols != ["article_id"]:
                return
            tx.execute(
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
            tx.execute(
                """
                INSERT INTO embeddings_v2 (article_id, model, dims, vector, created_at)
                SELECT article_id, model, dims, vector, created_at FROM embeddings
                """
            )
            tx.execute("DROP TABLE embeddings")
            tx.execute("ALTER TABLE embeddings_v2 RENAME TO embeddings")

    def close(self) -> None:
        """Close the underlying database connection or pool."""
        self._db.close()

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

        with self._db.transaction() as tx:
            for article in articles:
                processed += 1
                last_seen = _to_iso_utc(article.last_seen_at or article.fetched_at)
                published = _to_iso_utc(article.published_at)
                fetched = _to_iso_utc(article.fetched_at)

                existing = tx.execute(
                    "SELECT id, snippet, homepage_rank FROM articles WHERE id = ? OR url = ?",
                    (article.id, article.url),
                ).fetchone()

                if existing is None:
                    tx.execute(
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
                        best_rank = min(int(old_rank), new_rank)

                    old_snippet = existing["snippet"] or ""
                    best_snippet = (
                        article.snippet
                        if len(article.snippet) > len(old_snippet)
                        else old_snippet
                    )

                    tx.execute(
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

        return (processed, newly_inserted)

    def get_snippets_by_ids(self, article_ids: Sequence[str]) -> dict[str, str]:
        """Return existing non-empty snippets stored for the given article IDs."""
        if not article_ids:
            return {}
        placeholders = ",".join("?" for _ in article_ids)
        rows = self._db.execute(
            f"SELECT id, snippet FROM articles WHERE id IN ({placeholders})",
            list(article_ids),
        ).fetchall()
        return {str(row["id"]): str(row["snippet"]) for row in rows if row["snippet"]}

    def get_active_articles(
        self, window_hours: int, now_utc: datetime
    ) -> list[NormalizedArticle]:
        """Return articles published within the rolling window_hours before now_utc."""
        cutoff = _to_iso_utc(
            (now_utc.astimezone(UTC) if now_utc.tzinfo else now_utc.replace(tzinfo=UTC))
            - timedelta(hours=window_hours)
        )
        rows = self._db.execute(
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
                id=str(row["id"]),
                source_id=str(row["source_id"]),
                org_group=str(row["org_group"]),
                language=row["language"],
                url=str(row["url"]),
                title=str(row["title"]),
                snippet=str(row["snippet"] or ""),
                section=row["section"],
                homepage_rank=row["homepage_rank"],
                published_at=_from_iso_utc(str(row["published_at"])),
                fetched_at=_from_iso_utc(str(row["fetched_at"])),
                last_seen_at=_from_iso_utc(str(row["last_seen_at"])),
            )
            for row in rows
        ]

    def get_missing_embedding_ids(self, article_ids: Sequence[str], model: str) -> list[str]:
        """Return article IDs that do not yet have a cached vector for model."""
        if not article_ids:
            return []

        placeholders = ",".join("?" for _ in article_ids)
        rows = self._db.execute(
            f"""
            SELECT article_id FROM embeddings
            WHERE model = ? AND article_id IN ({placeholders})
            """,
            [model, *article_ids],
        ).fetchall()

        cached = {str(row["article_id"]) for row in rows}
        return [aid for aid in article_ids if aid not in cached]

    def save_embeddings(
        self,
        vectors: dict[str, np.ndarray],
        model: str,
        now_utc: datetime | None = None,
    ) -> None:
        """Persist float32 L2-normalized embedding blobs into storage."""
        if not vectors:
            return

        created_at = _to_iso_utc(now_utc or datetime.now(UTC))
        with self._db.transaction() as tx:
            for article_id, vec in vectors.items():
                arr = np.asarray(vec, dtype="<f4").ravel()
                tx.execute(
                    """
                    INSERT INTO embeddings (article_id, model, dims, vector, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (article_id, model) DO UPDATE SET
                        dims = EXCLUDED.dims,
                        vector = EXCLUDED.vector,
                        created_at = EXCLUDED.created_at
                    """,
                    (article_id, model, int(arr.shape[0]), arr.tobytes(), created_at),
                )

    def load_embeddings(self, article_ids: Sequence[str], model: str) -> dict[str, np.ndarray]:
        """Load cached embedding vectors for the given article IDs and model."""
        if not article_ids:
            return {}

        placeholders = ",".join("?" for _ in article_ids)
        rows = self._db.execute(
            f"""
            SELECT article_id, dims, vector FROM embeddings
            WHERE model = ? AND article_id IN ({placeholders})
            """,
            [model, *article_ids],
        ).fetchall()

        result: dict[str, np.ndarray] = {}
        for row in rows:
            vec = np.frombuffer(bytes(row["vector"]), dtype="<f4").copy()
            if vec.shape[0] == int(row["dims"]):
                result[str(row["article_id"])] = vec
        return result

    def get_cluster_analysis(self, model: str, cluster_hash: str) -> ClusterAnalysisItem | None:
        """Look up cached structured Gemini analysis for (model, cluster_hash)."""
        key = _analysis_cache_key(model, cluster_hash)
        row = self._db.execute(
            "SELECT payload_json FROM cluster_analyses WHERE cache_key = ?",
            (key,),
        ).fetchone()
        if row is None:
            return None
        return ClusterAnalysisItem.model_validate_json(str(row["payload_json"]))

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
        self._db.execute(
            """
            INSERT INTO cluster_analyses (
                cache_key, model, cluster_hash, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (cache_key) DO UPDATE SET
                model = EXCLUDED.model,
                cluster_hash = EXCLUDED.cluster_hash,
                payload_json = EXCLUDED.payload_json,
                created_at = EXCLUDED.created_at
            """,
            (key, model, cluster_hash, item.model_dump_json(), created_at),
        )

    def get_best_cluster_analysis(
        self,
        cluster_hash: str,
        preferred_models: Sequence[str],
    ) -> tuple[str, ClusterAnalysisItem] | None:
        """Return (model, item) for cluster_hash honoring preferred model priority order."""
        rows = self._db.execute(
            """
            SELECT model, payload_json, created_at FROM cluster_analyses
            WHERE cluster_hash = ?
            ORDER BY created_at DESC
            """,
            (cluster_hash,),
        ).fetchall()
        if not rows:
            return None

        by_model = {str(row["model"]): str(row["payload_json"]) for row in rows}
        for model in preferred_models:
            if model in by_model:
                return (model, ClusterAnalysisItem.model_validate_json(by_model[model]))
        first = rows[0]
        return (
            str(first["model"]),
            ClusterAnalysisItem.model_validate_json(str(first["payload_json"])),
        )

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
        self._db.execute(
            """
            INSERT INTO model_cooldowns (model, cooldown_until, reason, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (model) DO UPDATE SET
                cooldown_until = EXCLUDED.cooldown_until,
                reason = EXCLUDED.reason,
                updated_at = EXCLUDED.updated_at
            """,
            (model, until, reason, updated),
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

    def get_last_http_validators(self, source_id: str) -> tuple[str | None, str | None]:
        """Return latest stored (etag, last_modified) for conditional HTTP requests."""
        row = self._db.execute(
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
        self._db.execute(
            """
            INSERT INTO source_runs (
                run_id, source_id, status, articles_found, new_articles,
                etag, last_modified, latency_ms, error_message, checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (run_id, source_id) DO UPDATE SET
                status = EXCLUDED.status,
                articles_found = EXCLUDED.articles_found,
                new_articles = EXCLUDED.new_articles,
                etag = EXCLUDED.etag,
                last_modified = EXCLUDED.last_modified,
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
                record.etag,
                record.last_modified,
                record.latency_ms,
                record.error_message,
                _to_iso_utc(record.checked_at),
            ),
        )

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

        with self._db.transaction() as tx:
            cur_articles = tx.execute(
                "DELETE FROM articles WHERE published_at < ?",
                (article_cutoff,),
            )
            cur_analyses = tx.execute(
                "DELETE FROM cluster_analyses WHERE created_at < ?",
                (analysis_cutoff,),
            )
            cur_runs = tx.execute(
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
            cur_cooldowns = tx.execute(
                "DELETE FROM model_cooldowns WHERE cooldown_until <= ?",
                (now_iso,),
            )

        return {
            "articles_deleted": cur_articles.rowcount,
            "analyses_deleted": cur_analyses.rowcount,
            "source_runs_deleted": cur_runs.rowcount,
            "cooldowns_deleted": cur_cooldowns.rowcount,
        }
