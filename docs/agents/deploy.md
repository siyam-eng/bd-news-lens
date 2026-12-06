# Heroku & Neon Production Deployment

Runbook for deploying `bd-news-lens` to Heroku (`heroku` remote) against the Neon `production` branch.

## 1. Neon Branch & Auth Alignment

- Confirm the active Neon branch (`neon status`) matches the Postgres host in Heroku's `DATABASE_URL` (`production`, not `dev-multiuser`).
- Never copy `NEON_AUTH_BASE_URL` or `NEON_AUTH_JWKS_URL` from `.env.local` if `.env.local` targets a dev branch.
- When `neon.ts` enables Auth on `production`:
  - Run `neon deploy` on `production` and verify `neon neon-auth status --branch production`.
  - Register the live Heroku origin:
    ```bash
    neon neon-auth domain add https://bd-news-lens-3babac099921.herokuapp.com --branch production
    neon neon-auth domain list --branch production
    ```

## 2. Buildpack & Slug Guardrails

- Ordered Heroku buildpacks on `bd-news-lens`: `1. heroku/nodejs` (runs root `heroku-postbuild` with `--include=dev`, then prunes `web/node_modules`) followed by `2. heroku/python`.
- `requirements.txt` must stay synced with `backend/uv.lock` and end with non-editable `./backend` (enforced by `npm run verify:invariants`).
- Pin single-worker concurrency (`--workers 1` in `Procfile` and `WEB_CONCURRENCY=1` in Heroku Config Vars) so 512 MB Basic dynos stay under memory quota and keep in-process refresh locks consistent.
- Never exclude `web/src/` or `backend/src/` in `.slugignore` (Heroku applies `.slugignore` before buildpacks run).

## 3. Zero-Echo Config Vars & Release Propagation

Sync secrets (`DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `GEMINI_API_KEY`, `BDNEWS_ADMIN_EMAILS`) and production `NEON_AUTH_BASE_URL` / `NEON_AUTH_JWKS_URL` via a non-echoing subprocess—never print secret values or raw `heroku config` output.

Because `Procfile` declares a `release:` command (`bdnews db migrate --if-configured`), `heroku config:set` triggers an asynchronous release phase. Wait for that release to settle (`heroku releases -n 3 -a bd-news-lens`) before checking `heroku config --json -a bd-news-lens` for the updated keys.

## 4. Deploy & Post-Deploy Verification

1. Run `npm run verify` locally, commit deployable changes (keep `.env`, `.env.local`, and machine-local `scripts/` out of git), and push `git push heroku master`.
2. Confirm `heroku releases -n 5 -a bd-news-lens`, `heroku ps -a bd-news-lens` (`web.1: up`), and `heroku logs -n 60 -a bd-news-lens` (release migration exited `0`, zero `Error R14` or startup errors).
3. Probe live endpoints on `https://bd-news-lens-3babac099921.herokuapp.com`:
   - `GET /` → `200` with frontend HTML
   - `GET /healthz` → `200` with `"database_backend": "postgres"` and `"database_ok": true`
   - `GET /api/status` → `200` with `"llm_enabled": true`, `"database_backend": "postgres"`, `"database_ok": true`
   - `GET /api/auth/config` → `200` with `"auth_mode": "neon"` and the `production` branch `neon_auth_url`
   - `GET /api/editorials?unread=false&limit=1` → `200` JSON response
