# BD News Lens (`bdnews`)

Bilingual (**EN | বাংলা**) multi-perspective news aggregator for Bangladesh's online news portals. Monitors Bangla and English dailies, business outlets, online portals, state wires, and independent media; clusters reports covering the same event across languages; ranks stories by multi-signal importance; highlights editorial **Blindspots**; and generates outlet-cited bilingual framing comparisons.

Runs identically in **Local Interactive Mode** (`127.0.0.1:8000` with live Refresh) and **Static Scheduled Mode** (GitHub Actions cron deploying to GitHub Pages).

## Features

- **18 Starter Bangladeshi Portal Feeds** (10 Bangla, 8 English) configurable in `config/sources.yaml`.
- **3-Tier Resilient Ingestion:** Conditional RSS/Atom (`ETag`/`If-Modified-Since`), declarative homepage lead extraction (`homepage_rank`), and capped on-demand lead snippet fetching (`trafilatura`), strictly isolated per portal.
- **Cross-Lingual Clustering:** Multi-model semantic embedding cascade (`gemini-embedding-2` → `gemini-embedding-001`) with an automatic offline TF-IDF + curated Bangladeshi bilingual entity glossary fallback (`--no-llm`).
- **Explainable 0–100 Importance Score:** Combines Outlet Breadth (`35%`), Perspective & Bilingual Spread (`20%`), Front-Page Prominence (`20%`), Recency & Burst Velocity (`15%`), and Impact (`10%`), plus deterministic Blindspot detection.
- **Quota-Lean Multi-Model Cascade:** SQLite cluster-hash caching skips unchanged stories across runs, `model_cooldowns` skip rate-limited models without wasting calls, and batches advance automatically through `gemini-4-neon` → `gemini-4-hydrogen` → `gemini-3.8-flash` / `3.7` / `3.6` / `3.5` → `gemma-4-31b-it` / `26b-a4b-it` → `gemini-3.5-flash-lite` / `3.1-flash-lite` → `--no-llm`.
- **Bilingual Editorial Dashboard:** Svelte 5 + Vite UI with instant `EN | বাংলা` toggle, light/dark color-scheme support, perspective coverage bars, native source headlines drawer, and portal sync diagnostics modal.
- **BCS Editorial Reader & Essay Annotation Studio:** Full-text reader and paragraph-anchored annotation workspace covering 11 Bangladesh and international opinion/policy feeds (`config/editorials.yaml`), 6 BCS essay domain themes, manual/URL article import, and Markdown notebook export (`bcs-essay-notebook.md`).

## Quick Start (Local Mode)

### Prerequisites
- Python `>=3.12` and [`uv`](https://docs.astral.sh/uv/)
- Node.js `>=20` and `npm`

### 1. Install Dependencies & Build Frontend
```bash
uv --directory backend sync
npm --prefix web install && npm --prefix web run build
```

### 2. Configure Optional Gemini API Key
Copy `.env.example` to `.env` in the repository root and add your Gemini API key:
```bash
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=...
```
*(If `GEMINI_API_KEY` is omitted, the pipeline runs automatically in `--no-llm` mode using offline TF-IDF/glossary clustering and native headlines.)*

### 3. Run Pipeline & Launch Local Server
```bash
# Dry-check portal reachability
uv --directory backend run bdnews sources check --config ../config/sources.yaml --db ../data/news.db

# Generate digest.json (add --no-llm to skip Gemini calls explicitly)
uv --directory backend run bdnews run --config ../config/sources.yaml --db ../data/news.db --export ../web/dist/data

# Serve locally on http://127.0.0.1:8000 (use --auto-refresh-minutes 180 for background polling)
uv --directory backend run bdnews serve --config ../config/sources.yaml --db ../data/news.db --export ../web/dist/data --static-dir ../web/dist --editorials-config ../config/editorials.yaml --editorials-db ../data/editorials.db
```

### 4. BCS Editorial Reader & Essay Annotation Studio
```bash
# Dry-check editorial source reachability and extraction counts
uv --directory backend run bdnews editorials check --config ../config/editorials.yaml

# Fetch and store full-text editorials into SQLite (data/editorials.db)
uv --directory backend run bdnews editorials fetch --config ../config/editorials.yaml --db ../data/editorials.db

# Grade all stored editorials (0-100 BCS marks, Priority Tiers, Author Type, Analytical Mode)
uv --directory backend run bdnews editorials grade --db ../data/editorials.db --sources-config ../config/sources.yaml
```

Each editorial receives a **0–100 BCS Score** (`Relevance & Strategic Impact /35`, `Analytical Depth /30`, `Author Authority /15`, `Essay Craft /20`), a priority label (**Must Read** / **High Value** / **Worth Reading** / **Skim Later**), author classification, analytical mode, and BCS paper fit tags via an instant offline heuristic baseline upgraded by cached batched Gemini grading when `GEMINI_API_KEY` is configured.

Edit `config/editorials.yaml` to customize extraction thresholds (`settings`), BCS essay domains and keywords (`themes`), or Bangladesh/international opinion feeds (`sources`).

## GitHub Pages Deployment (Zero-Cost Static Mode)

1. Push the repository to GitHub.
2. In your repository **Settings → Pages**, set **Source** to **GitHub Actions**.
3. Under **Settings → Secrets and variables → Actions**, add `GEMINI_API_KEY` (optional; falls back to `--no-llm` if unset).
4. Trigger **Update Digest and Deploy Pages** manually from the Actions tab (runs automatically every 3 hours via cron `0 */3 * * *`).

## Heroku Deployment (Full Interactive Mode)

The repository is configured for Heroku's Node.js + Python buildpacks (`app.json`, `Procfile`, `.python-version`, `requirements.txt`, `.slugignore`, and `bdnews.asgi:create_app_from_env`):

```bash
# 1. Create the Heroku app and configure buildpacks in order (Node.js builds web/dist first, Python runs second)
heroku create <your-app-name>
heroku buildpacks:clear -a <your-app-name>
heroku buildpacks:add heroku/nodejs -a <your-app-name>
heroku buildpacks:add heroku/python -a <your-app-name>

# 2. Set optional Config Vars (omit DATABASE_URL to use ephemeral SQLite, or attach Neon / Heroku Postgres)
heroku config:set GEMINI_API_KEY=<your-key> -a <your-app-name>
# heroku config:set DATABASE_URL=<pooled-postgres-uri> DATABASE_URL_UNPOOLED=<direct-postgres-uri> -a <your-app-name>
# Or: heroku addons:create heroku-postgresql:essential-0 -a <your-app-name>

# 3. Deploy (or connect GitHub auto-deploys in the Heroku Dashboard)
git push heroku master
```

If you update dependencies in `backend/pyproject.toml` / `backend/uv.lock`, regenerate the root `requirements.txt` before pushing:

```bash
uv --directory backend export --frozen --no-dev --no-hashes --no-emit-project --output-file ../requirements.txt
printf "\n# Local backend package (non-editable for Heroku slug relocation)\n./backend\n" >> requirements.txt
```

## Customizing Portals & Perspectives

Edit `config/sources.yaml` directly to:
- Add, disable (`enabled: false`), or re-weight (`weight`) portals.
- Customize perspective buckets (`perspectives`) or re-tag outlets.
- Override model cascades (`llm.embedding_models`, `llm.analysis_models`) or ranking weights (`ranking.weights`, must sum to `1.0`).

## Running Offline Test Suites

```bash
# Backend unit & schema tests + lint
cd backend && uv run pytest && uv run ruff check src tests

# Frontend unit/component tests + typecheck + production build
cd web && npm test && npm run check && npm run build
```
