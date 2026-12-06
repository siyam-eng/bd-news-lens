# BD News Lens & BCS Editorial Studio — Workspace Rules

## Architecture & Persistence Boundaries
- **Dual Database Support (`backend/src/bdnews/db.py`)**: Production runtime uses Neon Lakebase Postgres when `DATABASE_URL` is configured (pooled `DATABASE_URL` with `autocommit=True` and `prepare_threshold=None` for queries; direct `DATABASE_URL_UNPOOLED` for DDL and batched `executemany` imports). Never execute DDL over the pooled `-pooler` endpoint.
- **Test Isolation**: Never implicitly read `DATABASE_URL` when a store (`NewsStore` / `EditorialStore`) is constructed with `database_url=None` — unit tests must remain isolated on temporary SQLite paths unless explicitly passed a Postgres URI.
- **SQL Compatibility**: Avoid SQLite-only syntax in shared queries (`INSERT OR REPLACE`, `PRAGMA` outside the SQLite branch, ungrouped columns in `GROUP BY`). Use `ON CONFLICT (...) DO UPDATE SET ...`, `BYTEA` (Postgres) / `BLOB` (SQLite) handled in DDL, and `jsonb_array_elements_text(...)` on Postgres vs `json_each(...)` on SQLite.
- **CLI Path Resolution**: Optional sibling paths (e.g., `--editorials-config`, `--editorials-db`) must default to `None` in CLI options and resolve relative to `--config` / `--db` so commands work identically from both repo root and `uv --directory backend`.

## Latency & Concurrency Rules
- Keep 1-RTT SQL on hot paths (`COUNT(*) OVER()`, `json_agg` subqueries, CTE `UPDATE ... RETURNING *`, `UPDATE ... RETURNING`). Do not re-introduce post-write confirmation `SELECT` queries.
- Keep FastAPI endpoints backed by synchronous `Database` calls defined as plain `def` (or explicitly offloaded via `asyncio.to_thread`) so Uvicorn's event loop never serializes concurrent requests.
- Never print or log `.env` secret values (`DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `GEMINI_API_KEY`). Keep `.env` and `.env.local` gitignored.

## Security, Scrape-First & Reader UX Invariants
- **No `{@html}`**: Never render scraped/edited editorial Markdown, titles, quotes, or annotations via Svelte `{@html}`. Use pure tokenized Svelte rendering (`web/src/lib/markdown.ts`).
- **Scrape-First Editorial Pipeline**: Fetch configured editorial feeds/indexes broadly and classify/grade content afterward rather than relying on brittle pre-scrape URL allowlists.
- **Typography & Refresh Persistence**: Keep `Serif` (`Literata` + `Noto Serif Bengali`) as the default reader font, persist reader font/size, filters, active workspace tab, selected editorial hash, and scroll position across page refreshes.
- **Optimistic Mutations & Cache Hygiene**: Keep editorial feed, reader, sidebar, and notebook mutations optimistic (`0 ms` UI updates with background sync and rollback on failure). Preserve hover prefetching and call `clearEditorialCaches()` in Vitest `afterEach` hooks.
- **Textarea Toolbar Stability**: When adding Markdown formatting controls on `<textarea>`, prevent focus theft (`onmousedown` `preventDefault()`), edit via `setRangeText(..., "preserve")`, focus with `{ preventScroll: true }`, and preserve both textarea `scrollTop` and `window.scrollY`.

## Agent skills

### Issue tracker

Issues are tracked in GitHub Issues (`siyam-eng/bd-news-lens`) via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role triage label vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout (`GLOSSARY.md` and `docs/adr/` at the repo root). See `docs/agents/domain.md`.

## Heroku Deployment & Production Invariants
- **Requirements Sync**: Keep root `requirements.txt` in sync with `backend/uv.lock` (`uv --directory backend export --frozen --no-dev --no-hashes --no-emit-project --output-file ../requirements.txt`) plus a non-editable `./backend` line (never `-e ./backend`, which breaks across Heroku slug relocation).
- **Single-Worker Memory & Lock Invariant**: Keep `--workers 1` in `Procfile` and `WEB_CONCURRENCY=1` in Heroku Config Vars / `app.json` so Uvicorn never inherits Heroku's default `WEB_CONCURRENCY=2` (prevents `Error R14` OOM on 512 MB Basic dynos and preserves in-process refresh locks).
- **Multi-Buildpack Order & `.slugignore`**: Heroku requires ordered buildpacks `1. heroku/nodejs` (builds `web/dist` via root `heroku-postbuild` with `--include=dev`, then cleans `web/node_modules`) followed by `2. heroku/python`. Never add `web/src/` or `backend/src/` to `.slugignore`, because `.slugignore` runs before buildpacks.
- **Production Config Vars Verification**: After deploying or updating Heroku Config Vars, verify `heroku releases` (`bdnews db migrate --if-configured`), `/healthz` (`"database_backend": "postgres"`, `"database_ok": true`), and `/api/status` (`"llm_enabled": true`).
