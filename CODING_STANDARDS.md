# Coding Standards

Review-stage engineering standards for `bd-news-lens`. Mechanical invariants (no `{@html`, `requirements.txt` sync, `.slugignore` safety, `--workers 1` in `Procfile`, Ruff, typechecking) are enforced deterministically by `npm run verify`.

## Persistence & SQL (`backend/src/bdnews/db.py`, `storage.py`)

- **Dual-dialect SQL**: Keep shared queries compatible with both SQLite and Neon Postgres. Use `ON CONFLICT (...) DO UPDATE SET ...` instead of `INSERT OR REPLACE`, keep `PRAGMA` inside SQLite-only branches, select/group all non-aggregated columns in `GROUP BY`, handle `BYTEA`/`BLOB` in DDL, and use `jsonb_array_elements_text(...)` on Postgres vs `json_each(...)` on SQLite.
- **1-RTT hot paths**: Use single-roundtrip queries (`COUNT(*) OVER()`, `json_agg` subqueries, CTE `UPDATE ... RETURNING *`, `UPDATE ... RETURNING`) instead of post-write confirmation `SELECT`s.
- **CLI sibling path resolution**: Default optional sibling paths (such as `--editorials-config` and `--editorials-db`) to `None` in CLI options and resolve them relative to `--config` / `--db` so commands behave identically from the repo root and from `uv --directory backend`.

## Concurrency, Ingestion & Rendering

- **Non-blocking FastAPI routes**: Define FastAPI endpoints backed by synchronous `Database` calls as plain `def` (or offload explicitly via `asyncio.to_thread`) so Uvicorn's event loop never serializes concurrent requests.
- **Tokenized Markdown rendering**: Render scraped/edited editorial Markdown, titles, quotes, and annotations strictly through the tokenized pipeline in `web/src/lib/editorialText.ts`—never inject raw HTML.
- **Scrape-first editorial pipeline**: Fetch configured editorial feeds broadly and classify/grade articles afterward rather than relying on brittle pre-scrape URL allowlists.

## Editorial Reader UX & Optimistic State

- **Typography & refresh persistence**: Keep `Serif` (`Literata` + `Noto Serif Bengali`) as the default reader font, and persist reader font/size, filters, active workspace tab, selected editorial hash, and scroll positions across reloads.
- **Optimistic mutations & cache hygiene**: Keep editorial feed, reader, sidebar, and notebook mutations optimistic (`0 ms` UI updates with background sync and rollback on failure). Preserve hover prefetching and call `clearEditorialCaches()` in Vitest `afterEach` hooks alongside `web/tests/setup.ts` global browser-state cleanup.
- **Textarea toolbar stability**: When adding Markdown formatting controls on `<textarea>`, prevent focus theft (`onmousedown` `preventDefault()`), edit via `setRangeText(..., "preserve")`, focus with `{ preventScroll: true }`, and preserve both `scrollTop` and `window.scrollY`.

## Test Isolation

- **Store isolation**: Keep `NewsStore` / `EditorialStore` isolated on temporary SQLite paths when `database_url=None`; never fall back to `os.getenv("DATABASE_URL")` inside constructors.
- **Env isolation**: Maintain `backend/tests/conftest.py`'s `isolate_env` fixture so `load_project_env()` calls in tests never leak `.env` / `.env.local` values into subsequent tests.
