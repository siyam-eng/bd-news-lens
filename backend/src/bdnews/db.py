"""Shared database connection manager supporting Neon Lakebase Postgres and local SQLite."""

from __future__ import annotations

import os
import sqlite3
import threading
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DbBackend = Literal["postgres", "sqlite"]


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
        db_path: Path | None = None,
        *,
        database_url: str | None = None,
        unpooled_url: str | None = None,
    ) -> None:
        if is_postgres_url(database_url):
            self.backend: DbBackend = "postgres"
            assert database_url is not None
            self.database_url: str | None = database_url.strip()
            self.unpooled_url: str | None = (
                unpooled_url.strip()
                if is_postgres_url(unpooled_url) and unpooled_url is not None
                else self.database_url
            )
            self.db_path = db_path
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
            if db_path is None:
                raise ValueError("db_path is required when database_url is not configured")
            self.backend = "sqlite"
            self.database_url = None
            self.unpooled_url = None
            self.db_path = Path(db_path)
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
