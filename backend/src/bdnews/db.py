"""Shared database connection manager supporting Neon Lakebase Postgres and local SQLite."""

from __future__ import annotations

import os
import sqlite3
import threading
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DbBackend = Literal["postgres", "sqlite"]

MODEL_COOLDOWN_CONFLICT_UPDATE = (
    "cooldown_until = CASE "
    "WHEN EXCLUDED.cooldown_until > model_cooldowns.cooldown_until "
    "THEN EXCLUDED.cooldown_until ELSE model_cooldowns.cooldown_until END, "
    "reason = CASE "
    "WHEN EXCLUDED.cooldown_until > model_cooldowns.cooldown_until "
    "THEN EXCLUDED.reason ELSE model_cooldowns.reason END, "
    "updated_at = CASE "
    "WHEN EXCLUDED.updated_at > model_cooldowns.updated_at "
    "THEN EXCLUDED.updated_at ELSE model_cooldowns.updated_at END"
)


@dataclass(frozen=True)
class TableSpec:
    """Declarative schema metadata co-located with store DDL for verification & import."""

    name: str
    columns: tuple[str, ...]
    conflict_cols: tuple[str, ...]
    byte_cols: frozenset[str] = frozenset()
    legacy_source_tables: tuple[str, ...] = ()
    on_conflict_update: str | None = None


def to_iso_utc(dt: datetime) -> str:
    """Format a datetime as an ISO-8601 UTC string with trailing 'Z'."""
    aware = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return aware.strftime("%Y-%m-%dT%H:%M:%SZ")


def from_iso_utc(value: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp string (accepting 'Z' or explicit offsets)."""
    normalized = value.replace("Z", "+00:00").replace("z", "+00:00")
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


_to_iso_utc = to_iso_utc
_from_iso_utc = from_iso_utc


def load_project_env(anchor_path: Path | None = None) -> None:
    """Load .env.local then .env from nearby project directories without overriding env."""
    candidate_dirs: list[Path] = []
    if anchor_path is not None:
        resolved = anchor_path.resolve()
        base = resolved if resolved.is_dir() else resolved.parent
        candidate_dirs.extend([base, base.parent, base.parent.parent])
    cwd = Path.cwd().resolve()
    candidate_dirs.extend([cwd, cwd.parent])

    seen: set[Path] = set()
    for directory in candidate_dirs:
        if directory in seen or not directory.is_dir():
            continue
        seen.add(directory)
        for filename in (".env.local", ".env"):
            env_file = directory / filename
            if env_file.is_file():
                load_dotenv(dotenv_path=env_file, override=False)


def is_postgres_url(value: str | None) -> bool:
    """Return True if value looks like a PostgreSQL connection URI."""
    if not value:
        return False
    lowered = value.strip().lower()
    return lowered.startswith("postgresql://") or lowered.startswith("postgres://")


def resolve_database_urls(
    database_url: str | None = None,
    unpooled_url: str | None = None,
) -> tuple[str | None, str | None]:
    """Resolve (pooled_url, direct_unpooled_url) from arguments or environment."""
    raw_pooled = database_url if database_url is not None else os.getenv("DATABASE_URL")
    pooled = raw_pooled.strip() if raw_pooled and raw_pooled.strip() else None
    if not is_postgres_url(pooled):
        return (None, None)

    raw_unpooled = (
        unpooled_url if unpooled_url is not None else os.getenv("DATABASE_URL_UNPOOLED")
    )
    unpooled = raw_unpooled.strip() if raw_unpooled and raw_unpooled.strip() else None
    if not is_postgres_url(unpooled):
        unpooled = pooled

    return (pooled, unpooled)


def resolve_store_target(
    db_path: Path | str | None = None,
    *,
    database_url: str | None = None,
    unpooled_url: str | None = None,
) -> tuple[Path | None, str | None, str | None]:
    """Resolve (db_path, database_url, unpooled_url) without reading environment variables."""
    effective_path: Path | None = None
    raw_url = database_url
    if isinstance(db_path, str) and is_postgres_url(db_path):
        raw_url = db_path
    elif db_path is not None:
        effective_path = Path(db_path)

    if is_postgres_url(raw_url):
        assert raw_url is not None
        pooled = raw_url.strip()
        direct = (
            unpooled_url.strip()
            if is_postgres_url(unpooled_url) and unpooled_url is not None
            else pooled
        )
        return (effective_path, pooled, direct)

    return (effective_path, None, None)


def json_array_contains_expr(column: str, backend: DbBackend) -> str:
    """Return a SQL predicate matching when a JSON array column contains parameter '?'."""
    if backend == "postgres":
        return (
            f"EXISTS (SELECT 1 FROM jsonb_array_elements_text({column}::jsonb) AS elem "
            "WHERE elem = ?)"
        )
    if backend == "sqlite":
        return f"EXISTS (SELECT 1 FROM json_each({column}) WHERE value = ?)"
    raise ValueError(f"Unsupported database backend: {backend!r}")


def translate_qmark_to_pyformat(sql: str) -> str:
    """Convert SQLite '?' placeholders to psycopg '%s' while ignoring quoted literals.

    Also escapes any literal '%' outside/inside literals to '%%' so parameterized
    psycopg queries never misinterpret '%' characters in SQL expressions.
    """
    out: list[str] = []
    in_single_quote = False
    i = 0
    length = len(sql)

    while i < length:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single_quote and i + 1 < length and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single_quote = not in_single_quote
            i += 1
            continue

        if not in_single_quote and ch == "?":
            out.append("%s")
        elif ch == "%":
            out.append("%%")
        else:
            out.append(ch)
        i += 1

    return "".join(out)


class BufferedCursor:
    """Materialized cursor result so pooled connections can be returned immediately."""

    def __init__(self, rows: Sequence[Mapping[str, Any]], rowcount: int) -> None:
        self._rows = list(rows)
        self._idx = 0
        self.rowcount = int(rowcount)

    def fetchone(self) -> Mapping[str, Any] | None:
        if self._idx >= len(self._rows):
            return None
        row = self._rows[self._idx]
        self._idx += 1
        return row

    def fetchall(self) -> list[Mapping[str, Any]]:
        if self._idx == 0:
            return list(self._rows)
        return list(self._rows[self._idx :])


class DbCursor:
    """Uniform cursor facade over sqlite3.Cursor and psycopg.Cursor."""

    def __init__(self, cursor: Any) -> None:
        self._cursor = cursor

    @property
    def rowcount(self) -> int:
        count = getattr(self._cursor, "rowcount", 0)
        return int(count) if count is not None and count >= 0 else 0

    def fetchone(self) -> Mapping[str, Any] | None:
        return self._cursor.fetchone()

    def fetchall(self) -> list[Mapping[str, Any]]:
        return list(self._cursor.fetchall())


class DbSession:
    """Transactional query session translating SQL placeholders when needed."""

    def __init__(self, conn: Any, backend: DbBackend) -> None:
        self._conn = conn
        self.backend = backend

    def execute(self, sql: str, params: Sequence[Any] = ()) -> DbCursor:
        if self.backend == "postgres":
            if params:
                pg_sql = translate_qmark_to_pyformat(sql)
                cur = self._conn.execute(pg_sql, tuple(params))
            else:
                cur = self._conn.execute(sql)
            return DbCursor(cur)

        cur = self._conn.execute(sql, tuple(params))
        return DbCursor(cur)


def _materialize_pg_cursor(cur: Any) -> BufferedCursor:
    rowcount = getattr(cur, "rowcount", 0)
    rc = int(rowcount) if rowcount is not None and rowcount >= 0 else 0
    rows = list(cur.fetchall()) if getattr(cur, "description", None) is not None else []
    return BufferedCursor(rows, rc)


def _materialize_sqlite_cursor(cur: sqlite3.Cursor) -> BufferedCursor:
    rc = int(cur.rowcount) if cur.rowcount is not None and cur.rowcount >= 0 else 0
    rows = list(cur.fetchall()) if cur.description is not None else []
    return BufferedCursor(rows, rc)


class Database:
    """Dual SQLite / Neon Postgres persistence engine.

    Uses Neon's pooled ``DATABASE_URL`` (autocommit PgBouncer transaction mode
    with ``prepare_threshold=None``) for 1-RTT runtime queries, and direct
    ``DATABASE_URL_UNPOOLED`` for schema DDL.
    """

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
        if effective_url is not None:
            self.backend: DbBackend = "postgres"
            self.database_url: str | None = effective_url
            self.unpooled_url: str | None = effective_unpooled
            self.db_path = effective_path
            self._lock: threading.Lock | None = None
            self._sqlite_conn: sqlite3.Connection | None = None
            self._pool: ConnectionPool[Any] | None = ConnectionPool(
                conninfo=self.database_url,
                min_size=2,
                max_size=8,
                max_idle=240.0,
                kwargs={
                    "row_factory": dict_row,
                    "prepare_threshold": None,
                    "autocommit": True,
                    "connect_timeout": 15,
                    "keepalives": 1,
                    "keepalives_idle": 30,
                    "keepalives_interval": 10,
                    "keepalives_count": 3,
                },
                open=True,
            )
        else:
            if effective_path is None:
                raise ValueError("db_path is required when database_url is not configured")
            self.backend = "sqlite"
            self.database_url = None
            self.unpooled_url = None
            self.db_path = effective_path
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._pool = None
            self._lock = threading.Lock()
            self._sqlite_conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self._sqlite_conn.row_factory = sqlite3.Row
            with self._lock:
                self._sqlite_conn.execute("PRAGMA journal_mode=WAL;")
                self._sqlite_conn.execute("PRAGMA foreign_keys=ON;")
                self._sqlite_conn.execute("PRAGMA busy_timeout=5000;")
                self._sqlite_conn.commit()

    def json_array_contains_expr(self, column: str) -> str:
        """Return a dialect-appropriate SQL predicate checking JSON array membership."""
        return json_array_contains_expr(column, self.backend)

    def run_ddl(self, statements: Sequence[str]) -> None:
        """Execute schema DDL statements on direct connection (Postgres) or SQLite."""
        cleaned = [stmt.strip().rstrip(";") for stmt in statements if stmt and stmt.strip()]
        if not cleaned:
            return

        if self.backend == "postgres":
            assert self.unpooled_url is not None
            batch_sql = ";\n".join(cleaned) + ";"
            with psycopg.connect(
                self.unpooled_url,
                autocommit=True,
                connect_timeout=15,
            ) as conn:
                conn.execute(batch_sql)
            return

        assert self._lock is not None and self._sqlite_conn is not None
        with self._lock:
            for stmt in cleaned:
                self._sqlite_conn.execute(stmt)
            self._sqlite_conn.commit()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> BufferedCursor:
        """Execute a single statement in 1 RTT (Postgres autocommit or SQLite)."""
        if self.backend == "postgres":
            assert self._pool is not None
            pg_sql = translate_qmark_to_pyformat(sql) if params else sql
            bound = tuple(params) if params else None
            last_exc: Exception | None = None
            for attempt in range(2):
                with self._pool.connection() as conn:
                    try:
                        if bound is not None:
                            cur = conn.execute(pg_sql, bound)
                        else:
                            cur = conn.execute(pg_sql)
                        return _materialize_pg_cursor(cur)
                    except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                        last_exc = exc
                        try:
                            conn.close()
                        except Exception:
                            pass
                        if attempt == 0:
                            continue
                        raise
            assert last_exc is not None
            raise last_exc

        assert self._lock is not None and self._sqlite_conn is not None
        stripped = sql.lstrip().upper()
        needs_commit = not stripped.startswith(("SELECT", "WITH", "PRAGMA")) or (
            "INSERT " in stripped or "UPDATE " in stripped or "DELETE " in stripped
        )
        with self._lock:
            try:
                cur = self._sqlite_conn.execute(sql, tuple(params))
                result = _materialize_sqlite_cursor(cur)
                if needs_commit:
                    self._sqlite_conn.commit()
                return result
            except Exception:
                if needs_commit:
                    self._sqlite_conn.rollback()
                raise

    @contextmanager
    def transaction(self) -> Iterator[DbSession]:
        """Yield a transactional DbSession that commits cleanly or rolls back on error."""
        if self.backend == "postgres":
            assert self._pool is not None
            last_exc: Exception | None = None
            for attempt in range(2):
                yielded = False
                with self._pool.connection() as conn:
                    try:
                        with conn.transaction():
                            yielded = True
                            yield DbSession(conn, "postgres")
                        return
                    except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                        if yielded or attempt > 0:
                            raise
                        last_exc = exc
                        try:
                            conn.close()
                        except Exception:
                            pass
            if last_exc is not None:
                raise last_exc
            return

        assert self._lock is not None and self._sqlite_conn is not None
        with self._lock:
            try:
                yield DbSession(self._sqlite_conn, "sqlite")
                self._sqlite_conn.commit()
            except Exception:
                self._sqlite_conn.rollback()
                raise

    def ping(self) -> bool:
        """Return True if the underlying database responds to SELECT 1."""
        try:
            row = self.execute("SELECT 1 AS ok").fetchone()
            return row is not None
        except Exception:
            return False

    def close(self) -> None:
        """Close connection pool or SQLite connection."""
        if self._pool is not None:
            self._pool.close()
            self._pool = None
        if self._sqlite_conn is not None and self._lock is not None:
            with self._lock:
                self._sqlite_conn.close()
                self._sqlite_conn = None


def _read_pg_count(pg_conn: Any, table_name: str) -> int:
    row = pg_conn.execute(f"SELECT COUNT(*) AS cnt FROM {table_name}").fetchone()
    if row is None:
        return 0
    if isinstance(row, Mapping):
        if "cnt" in row:
            return int(row["cnt"])
        return int(next(iter(row.values())))
    return int(row[0])


def _extract_sqlite_row_values(
    row: Any,
    columns: Sequence[str],
    byte_cols: frozenset[str],
) -> list[Any]:
    if isinstance(row, (sqlite3.Row, Mapping)):
        raw_values = [row[col] for col in columns]
    else:
        raw_values = list(row)
    if not byte_cols:
        return raw_values
    return [
        bytes(val) if (col in byte_cols and val is not None) else val
        for col, val in zip(columns, raw_values, strict=True)
    ]


def verify_postgres_schema(
    unpooled_url: str,
    table_specs: Sequence[TableSpec],
    *,
    connect_timeout: int = 15,
) -> list[tuple[str, int]]:
    """Verify Postgres schema tables exist over unpooled_url and return (table, count) rows."""
    if not is_postgres_url(unpooled_url):
        raise ValueError("unpooled_url must be a PostgreSQL connection URI")

    unique_names = list(dict.fromkeys(spec.name for spec in table_specs))
    counts: list[tuple[str, int]] = []
    with psycopg.connect(unpooled_url, connect_timeout=connect_timeout) as conn:
        for name in unique_names:
            counts.append((name, _read_pg_count(conn, name)))
    return counts


def copy_sqlite_table(
    src_conn: sqlite3.Connection,
    pg_conn: Any,
    spec: TableSpec,
) -> tuple[int, int]:
    """Copy all rows from a SQLite table (or legacy fallback) into Postgres via TableSpec."""
    src_table: str | None = None
    for candidate in (spec.name, *spec.legacy_source_tables):
        exists = src_conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (candidate,),
        ).fetchone()
        if exists is not None:
            src_table = candidate
            break

    if src_table is None:
        return (0, _read_pg_count(pg_conn, spec.name))

    available_cols = {
        str(row[1])
        for row in src_conn.execute(f"PRAGMA table_info({src_table})").fetchall()
    }
    copy_cols = tuple(col for col in spec.columns if col in available_cols)
    if not copy_cols:
        return (0, _read_pg_count(pg_conn, spec.name))

    col_list = ", ".join(copy_cols)
    src_rows = src_conn.execute(f"SELECT {col_list} FROM {src_table}").fetchall()
    if not src_rows:
        return (0, _read_pg_count(pg_conn, spec.name))

    placeholders = ", ".join("%s" for _ in copy_cols)
    conflict_target = ", ".join(spec.conflict_cols)
    conflict_clause = (
        f"ON CONFLICT ({conflict_target}) DO UPDATE SET {spec.on_conflict_update}"
        if spec.on_conflict_update
        else f"ON CONFLICT ({conflict_target}) DO NOTHING"
    )
    insert_sql = f"INSERT INTO {spec.name} ({col_list}) VALUES ({placeholders}) {conflict_clause}"

    batch_params = [
        _extract_sqlite_row_values(row, copy_cols, spec.byte_cols)
        for row in src_rows
    ]
    before_count = _read_pg_count(pg_conn, spec.name)
    with pg_conn.cursor() as cur:
        cur.executemany(insert_sql, batch_params)

    after_count = _read_pg_count(pg_conn, spec.name)
    return (max(0, after_count - before_count), after_count)


def import_sqlite_to_postgres(
    unpooled_url: str,
    sources: Sequence[tuple[Path, Sequence[TableSpec]]],
    *,
    connect_timeout: int = 30,
) -> list[tuple[str, int, int]]:
    """Idempotently copy tables from one or more SQLite DBs into Postgres over unpooled_url."""
    if not is_postgres_url(unpooled_url):
        raise ValueError("unpooled_url must be a PostgreSQL connection URI")

    aggregated: dict[str, tuple[int, int]] = {}
    with psycopg.connect(unpooled_url, connect_timeout=connect_timeout) as pg_conn:
        for sqlite_path, specs in sources:
            db_file = Path(sqlite_path)
            if not db_file.is_file():
                continue
            src_conn = sqlite3.connect(db_file)
            src_conn.row_factory = sqlite3.Row
            try:
                for spec in specs:
                    inserted, total = copy_sqlite_table(src_conn, pg_conn, spec)
                    prev_inserted, _ = aggregated.get(spec.name, (0, 0))
                    aggregated[spec.name] = (prev_inserted + inserted, total)
            finally:
                src_conn.close()
        pg_conn.commit()

    return [(name, ins, total) for name, (ins, total) in aggregated.items()]
