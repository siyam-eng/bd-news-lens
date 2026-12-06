"""Reusable fake Postgres driver stand-in for offline dialect & import contract tests."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from typing import Any

_COUNT_RE = re.compile(r"^\s*SELECT\s+COUNT\(\*\)(?:\s+AS\s+cnt)?\s+FROM\s+(\w+)\s*;?\s*$", re.I)
_INSERT_RE = re.compile(
    r"^\s*INSERT\s+INTO\s+(\w+)\s*\(([^)]+)\)\s*VALUES\s*\(([^)]+)\)\s*"
    r"ON\s+CONFLICT\s*\(([^)]+)\)\s*(DO\s+NOTHING|DO\s+UPDATE\s+SET\s+.+?)\s*;?\s*$",
    re.I | re.S,
)


class FakePgCursor:
    """In-memory cursor supporting fetchone, fetchall, and executemany."""

    def __init__(
        self,
        driver: FakePgDriver,
        rows: Sequence[Any] = (),
        *,
        rowcount: int = 0,
        has_result: bool = True,
    ) -> None:
        self._driver = driver
        self._rows = list(rows)
        self._idx = 0
        self.rowcount = rowcount
        self.description = [("col",)] if has_result else None

    def __enter__(self) -> FakePgCursor:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def fetchone(self) -> Any:
        if self._idx >= len(self._rows):
            return None
        row = self._rows[self._idx]
        self._idx += 1
        return row

    def fetchall(self) -> list[Any]:
        if self._idx == 0:
            return list(self._rows)
        return list(self._rows[self._idx :])

    def executemany(self, sql: str, param_seq: Sequence[Sequence[Any]]) -> None:
        batch = [list(p) for p in param_seq]
        self._driver.executemany_calls.append((sql, batch))
        self._driver.apply_insert_batch(sql, batch)


class FakePgConnection:
    """In-memory connection stand-in recording SQL and supporting transactions."""

    def __init__(self, driver: FakePgDriver, *, dict_rows: bool = True) -> None:
        self._driver = driver
        self._dict_rows = dict_rows
        self.committed = False
        self.closed = False

    def __enter__(self) -> FakePgConnection:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def cursor(self) -> FakePgCursor:
        return FakePgCursor(self._driver, has_result=False)

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> FakePgCursor:
        bound = tuple(params) if params is not None else None
        self._driver.executed.append((sql, bound))
        return self._driver.handle_execute(sql, bound, dict_rows=self._dict_rows)

    @contextmanager
    def transaction(self):  # type: ignore[no-untyped-def]
        self._driver.transaction_count += 1
        yield self

    def commit(self) -> None:
        self.committed = True
        self._driver.commits += 1

    def close(self) -> None:
        self.closed = True


class FakePgDriver:
    """Configurable stand-in for psycopg.connect and psycopg_pool.ConnectionPool."""

    def __init__(self, *, tuple_counts: bool = False) -> None:
        self.tuple_counts = tuple_counts
        self.connect_calls: list[tuple[str, dict[str, Any]]] = []
        self.pool_calls: list[tuple[str, dict[str, Any]]] = []
        self.executed: list[tuple[str, tuple[Any, ...] | None]] = []
        self.executemany_calls: list[tuple[str, list[list[Any]]]] = []
        self.tables: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
        self.commits = 0
        self.transaction_count = 0
        self._handlers: list[
            tuple[Callable[[str, tuple[Any, ...] | None], bool], list[dict[str, Any]]]
        ] = []

    def add_handler(
        self,
        predicate: Callable[[str, tuple[Any, ...] | None], bool],
        rows: Sequence[dict[str, Any]],
    ) -> None:
        self._handlers.append((predicate, [dict(r) for r in rows]))

    def connect(self, conninfo: str, **kwargs: Any) -> FakePgConnection:
        self.connect_calls.append((conninfo, dict(kwargs)))
        return FakePgConnection(self, dict_rows=not self.tuple_counts)

    def make_pool_class(self) -> type[Any]:
        driver = self

        class FakePool:
            def __init__(self, conninfo: str = "", **kwargs: Any) -> None:
                driver.pool_calls.append((conninfo, dict(kwargs)))

            @contextmanager
            def connection(self):  # type: ignore[no-untyped-def]
                yield FakePgConnection(driver, dict_rows=True)

            def close(self) -> None:
                return None

        return FakePool

    def install(self, monkeypatch: Any) -> None:
        monkeypatch.setattr("bdnews.db.psycopg.connect", self.connect)
        monkeypatch.setattr("bdnews.db.ConnectionPool", self.make_pool_class())

    def handle_execute(
        self,
        sql: str,
        params: tuple[Any, ...] | None,
        *,
        dict_rows: bool,
    ) -> FakePgCursor:
        count_match = _COUNT_RE.match(sql)
        if count_match:
            table_name = count_match.group(1)
            cnt = len(self.tables.get(table_name, {}))
            row: Any = {"cnt": cnt} if dict_rows else (cnt,)
            return FakePgCursor(self, [row], rowcount=1, has_result=True)

        if "SELECT 1 AS ok" in sql:
            return FakePgCursor(self, [{"ok": 1}], rowcount=1, has_result=True)

        for predicate, rows in self._handlers:
            if predicate(sql, params):
                return FakePgCursor(self, rows, rowcount=len(rows), has_result=True)

        return FakePgCursor(self, [], rowcount=0, has_result=False)

    def apply_insert_batch(self, sql: str, batch: Sequence[Sequence[Any]]) -> None:
        match = _INSERT_RE.match(sql)
        if not match:
            raise AssertionError(f"Unexpected executemany SQL: {sql}")
        table_name = match.group(1)
        columns = [c.strip() for c in match.group(2).split(",")]
        conflict_cols = [c.strip() for c in match.group(4).split(",")]
        conflict_action = match.group(5).strip().upper()
        store = self.tables.setdefault(table_name, {})

        for values in batch:
            row = dict(zip(columns, values, strict=True))
            key = tuple(row[col] for col in conflict_cols)
            if key not in store:
                store[key] = row
                continue
            if conflict_action.startswith("DO UPDATE"):
                existing = store[key]
                if table_name == "model_cooldowns":
                    if str(row["cooldown_until"]) > str(existing["cooldown_until"]):
                        existing["cooldown_until"] = row["cooldown_until"]
                        existing["reason"] = row["reason"]
                    if str(row["updated_at"]) > str(existing["updated_at"]):
                        existing["updated_at"] = row["updated_at"]
                else:
                    existing.update(row)
