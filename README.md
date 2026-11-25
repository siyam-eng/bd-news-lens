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
uv --directory backend run bdnews serve --config ../config/sources.yaml --db ../data/news.db --export ../web/dist/data --static-dir ../web/dist
```

## GitHub Pages Deployment (Zero-Cost Static Mode)

1. Push the repository to GitHub.
2. In your repository **Settings → Pages**, set **Source** to **GitHub Actions**.
3. Under **Settings → Secrets and variables → Actions**, add `GEMINI_API_KEY` (optional; falls back to `--no-llm` if unset).
4. Trigger **Update Digest and Deploy Pages** manually from the Actions tab (runs automatically every 3 hours via cron `0 */3 * * *`).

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
