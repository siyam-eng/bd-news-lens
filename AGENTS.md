# BD News Lens & BCS Editorial Studio — Workspace Rules

## Hard Always-On Invariants
- **Secrets**: Never print or log `.env` / `.env.local` secret values (`DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `GEMINI_API_KEY`, `BDNEWS_ADMIN_EMAILS`). Keep `.env` and `.env.local` gitignored.
- **Database Endpoints**: Never execute Postgres DDL over the pooled `-pooler` endpoint (`DATABASE_URL`); use `DATABASE_URL_UNPOOLED` for DDL and batched `executemany` imports (`backend/src/bdnews/db.py`).
- **Test Store Isolation**: Never implicitly read `DATABASE_URL` when constructing `NewsStore` or `EditorialStore` with `database_url=None`.

## Verification
- Run `npm run verify` from the repo root (runs `ruff check`, `pytest -q`, `tsc --noEmit`, `vitest run`, `vite build`, and `tools/check_invariants.py`).

## Navigation Pointers
- **Review standards, SQL/concurrency patterns, & reader UX invariants** → [CODING_STANDARDS.md](CODING_STANDARDS.md)
- **Heroku & Neon production deployment, config vars, & post-deploy checks** → [docs/agents/deploy.md](docs/agents/deploy.md)
- **GitHub Issues (`siyam-eng/bd-news-lens` via `gh`)** → [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md)
- **Issue triage labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`)** → [docs/agents/triage-labels.md](docs/agents/triage-labels.md)
- **Domain glossary & ADRs (`GLOSSARY.md`, `docs/adr/`)** → [docs/agents/domain.md](docs/agents/domain.md)
