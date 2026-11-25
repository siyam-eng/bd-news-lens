# BD News Lens — Architectural Design Specification

**Date:** 2026-11-25  
**Status:** Approved  
**Project Name:** BD News Lens (`bdnews`)  
**Workspace:** `/home/siyam/Work/news-aggregator`

---

## 1. Overview, Goals & Non-Goals

### 1.1 Problem Statement
Bangladesh's online news ecosystem spans major Bangla dailies, English-language dailies, business-focused outlets, fast online portals, state wire services, and independent investigative publications. Major national events are frequently covered with noticeably different headline framing, lead emphasis, and editorial priority across Bangla and English portals—or covered heavily by one segment while largely absent in another.

**BD News Lens** aggregates articles from configurable Bangladeshi news portals in both Bangla and English, links cross-lingual reports covering the same underlying event, ranks stories by multi-signal importance, highlights editorial coverage balance and "Blindspots," and presents synthesized bilingual (`EN | বাংলা`) summaries and outlet-cited framing comparisons in a clean editorial web dashboard.

### 1.2 Core Goals
1. **Bilingual Multi-Portal Monitoring:** Ingest headlines, timestamps, front-page prominence signals, and brief snippets from 18 configured Bangladeshi portal feeds across 17 news organizations (10 Bangla, 8 English) via RSS/Atom/News Sitemaps and declarative homepage lead extraction.
2. **Cross-Lingual Event Clustering:** Group Bangla and English articles describing the same real-world event using `gemini-embedding-2` (with deterministic offline TF-IDF + bilingual glossary fallback in `--no-llm` mode).
3. **Explainable Importance Prioritization:** Score every story cluster on a transparent 0–100 scale combining outlet breadth, cross-perspective & bilingual spread, front-page prominence, recency/burst velocity, and Gemini-assessed public significance.
4. **Perspective & Framing Comparison:** Surface Ground News–style perspective breakdowns, deterministic Blindspot detection, and concrete outlet-cited framing differences in both English and Bangla (`EN | বাংলা` UI toggle).
5. **Quota-Lean Gemini Integration + `--no-llm` Resilience:** Cache article embeddings and cluster analyses in SQLite so unchanged clusters cost zero API calls, batch analysis calls across multiple clusters, and degrade cleanly from `gemini-4-neon` → `gemini-4-hydrogen` → `--no-llm`.
6. **Dual-Mode Delivery:** Serve the exact same static frontend and `digest.json` contract in both:
   - **Local Interactive Mode:** `127.0.0.1:8000` FastAPI server with an in-UI **Refresh Now** trigger and optional background scheduler.
   - **Static Scheduled Mode:** GitHub Actions cron (every 3 hours) deploying `web/dist/` + `digest.json` to GitHub Pages at zero hosting cost.

### 1.3 Explicit Non-Goals (v1 Scope Boundaries)
- **No user accounts, comments, or personalization backend:** Single-user / public read-only dashboard; UI preferences (language, theme, active filters) stay in browser `localStorage`.
- **No push notification bots:** Telegram, email, RSS-out, and desktop push digests are out of scope for v1.
- **No full-article scraping or republication:** Only headlines, canonical links, publication metadata, homepage rank, short snippets (`<= 400` characters), and synthesized bilingual summaries are stored and displayed. Users click outbound links to read full articles on source portals.
- **No paid cloud databases or external scraping SaaS:** Persistence uses local SQLite (`data/news.db`), cached across GitHub Actions runs via `actions/cache`.

---

## 2. System Architecture & Dual-Mode Runtime

### 2.1 High-Level Data Flow

```text
config/sources.yaml (18 BD Bangla & English portal feeds, perspectives, ranking weights)
        │
        ▼
[1. Ingest]       Async httpx + feedparser (RSS/Atom/Sitemap) + CSS homepage lead scraper
                  (Strict per-source timeout & isolation; ETag/If-Modified-Since caching)
        │
        ▼
[2. Normalize]    Bangla Unicode NFC (preserving ZWJ/ZWNJ), URL canonicalization,
    & Store       Asia/Dhaka (+06:00) date parsing → SQLite (data/news.db, WAL mode)
        │
        ▼
[3. Cluster]      Rolling 36h pool → gemini-embedding-2 (new articles only) +
                  average-linkage agglomerative clustering (or TF-IDF/entity fallback)
        │
        ▼
[4. Rank &]       0–100 weighted importance score (breadth 35%, diversity 20%,
    Blindspots    prominence 20%, recency 15%, impact 10%) + deterministic Blindspots
        │
        ▼
[5. Analyze]      Top 25 clusters + top 5 Blindspots → batched Gemini structured JSON
                  (gemini-4-neon → gemini-4-hydrogen fallback → skipped in --no-llm)
                  Cached by SHA-256(model + sorted(article_ids)) in SQLite
        │
        ▼
[6. Export]       Atomic write (temp file + os.replace) → digest.json + YYYY-MM-DD.json
        │
        ├──► Static Mode (GitHub Pages):
        │      GitHub Actions (0 */3 * * *) runs `bdnews run --export web/dist/data`
        │      and deploys static Svelte bundle + digest.json via actions/deploy-pages.
        │
        └──► Local Mode (127.0.0.1:8000):
               FastAPI serves static web/dist/ + GET /api/status + POST /api/refresh.
               Frontend auto-detects /api/status and reveals live Refresh controls.
```

### 2.2 Technology Stack & Host Toolchains
- **Backend / Pipeline:** Python `>=3.12` (verified host Python 3.14.8), dependency and environment management via `uv`.
  - HTTP & Parsing: `httpx` (async), `feedparser`, `beautifulsoup4` + `lxml`, `trafilatura` (lead snippet extraction only), `pyyaml`, `pydantic>=2`.
  - AI & Clustering: `google-genai` (official Gemini SDK), `numpy`, `scikit-learn` (TF-IDF & cosine similarity for `--no-llm` fallback).
  - Local Server & CLI: `fastapi`, `uvicorn`, `typer` (or `argparse`).
- **Storage:** Built-in Python `sqlite3` in WAL mode (`data/news.db`).
- **Frontend:** Svelte 5 + TypeScript + Vite (verified host Node v26.13.1). Svelte 5 compiles components into minimal surgical DOM updates (~15–20 KB gzipped runtime) with zero virtual-DOM diffing overhead and requires no HTML rebuild when `digest.json` updates.

### 2.3 Dual-Mode Runtime Contract

#### Local Interactive Mode (`bdnews serve`)
Binding strictly to `127.0.0.1:8000` (configurable port, never `0.0.0.0` by default):
- Serves the prebuilt static frontend from `web/dist/` (with `data/digest.json` mounted/served directly from the configured export directory).
- Optional `--auto-refresh-minutes N` flag starts an `asyncio` background timer inside Uvicorn lifespan to periodically refresh `digest.json`.
- Exposes two JSON API endpoints:
  1. `GET /api/status`
     ```json
     {
       "mode": "local",
       "refreshing": false,
       "stage": "idle",
       "stage_detail": null,
       "last_run_at": "2026-11-25T14:30:00+06:00",
       "last_error": null,
       "llm_enabled": true
     }
     ```
     `stage` transitions through: `"idle"` → `"ingesting"` → `"clustering"` → `"ranking"` → `"analyzing"` → `"exporting"` → `"idle"`.
  2. `POST /api/refresh`
     - Optional JSON body: `{ "no_llm": false }`.
     - Protected by a single-flight `asyncio.Lock`. If a refresh is already active, returns **`409 Conflict`** with `{ "detail": "Refresh already in progress", "stage": "..." }`.
     - Otherwise spawns the pipeline run asynchronously, returning **`202 Accepted`** with `{ "started": true, "stage": "ingesting" }`. The frontend polls `GET /api/status` every 1.5s while `refreshing === true` and re-fetches `data/digest.json?t=<timestamp>` upon returning to `"idle"`.

#### Static Scheduled Mode (GitHub Pages + GitHub Actions)
Workflow at `.github/workflows/update-digest.yml`:
- **Triggers:** `schedule: [{ cron: "0 */3 * * *" }]` (every 3 hours) + `workflow_dispatch`.
- **Execution sequence:**
  1. Checkout repository; install `uv` & Python dependencies (`uv sync --frozen`) and Node dependencies (`npm ci` in `web/`).
  2. Restore `data/news.db` via `actions/cache` (keyed on `bdnews-sqlite-${{ github.run_id }}` with restore-key prefix `bdnews-sqlite-`) so previously fetched article embeddings and cluster analyses carry forward across runs.
  3. Build static frontend (`npm --prefix web run build` → `web/dist/`).
  4. Run `uv run bdnews run --export web/dist/data` with `GEMINI_API_KEY` injected from GitHub Repository Secrets (if unset or quota fails, falls back automatically according to Section 6.4).
  5. Save updated `data/news.db` to `actions/cache`.
  6. Upload `web/dist/` via `actions/upload-pages-artifact` and publish via `actions/deploy-pages`.
- **Frontend auto-detection:** On mount, `web/src/lib/api.ts` fetches `./api/status` (with a 1500ms timeout and `Accept: application/json`). A `200 OK` JSON response containing `mode === "local"` activates the Refresh button and stage indicator; a `404`, non-JSON fallback HTML, or network error silently sets `isLocalMode = false` and hides local-only controls.

### 2.4 Repository Directory Layout

```text
news-aggregator/
├── .github/
│   └── workflows/
│       └── update-digest.yml          # Scheduled 3h scrape + Gemini batch + Pages deploy
├── config/
│   └── sources.yaml                   # Portal registry, perspective taxonomy, LLM & ranking config
├── data/                              # Git-ignored local SQLite DB & working snapshots
│   └── news.db
├── docs/
│   └── superpowers/
│       └── specs/
│           └── 2026-11-25-bd-news-aggregator-design.md
├── backend/
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── src/
│   │   └── bdnews/
│   │       ├── __init__.py
│   │       ├── cli.py                 # `bdnews run`, `bdnews serve`, `bdnews sources check`
│   │       ├── config.py              # Pydantic validation of sources.yaml & env overrides
│   │       ├── models.py              # Domain models & Digest v1 Pydantic export schema
│   │       ├── storage.py             # SQLite WAL store, migrations, embedding/LLM cache, pruning
│   │       ├── server.py              # FastAPI local app (/api/status, /api/refresh, static mount)
│   │       ├── ingest/
│   │       │   ├── __init__.py
│   │       │   ├── fetcher.py         # Global/per-domain semaphores, ETag cache, fault isolation
│   │       │   ├── rss.py             # RSS / Atom / News Sitemap parser
│   │       │   ├── homepage.py        # Declarative CSS lead extractor (captures homepage_rank)
│   │       │   ├── snippet.py         # On-demand trafilatura lead snippet fetcher (<= 400 chars)
│   │       │   └── normalize.py       # Unicode NFC + ZWJ/ZWNJ hygiene, URL canon, BST/Bangla dates
│   │       └── pipeline/
│   │           ├── __init__.py
│   │           ├── cluster.py         # gemini-embedding-2 + avg-linkage + TF-IDF/entity fallback
│   │           ├── glossary.py        # Curated BD bilingual entity dictionary for --no-llm mode
│   │           ├── rank.py            # 5-signal 0–100 scoring + deterministic Blindspot detector
│   │           ├── analyze.py         # Batched Gemini JSON synthesis + 3-tier fallback chain
│   │           └── runner.py          # End-to-end orchestrator + atomic digest.json writer
│   └── tests/
│       ├── fixtures/                  # Saved Bangla/English RSS, Atom, and HTML homepage snapshots
│       ├── test_normalize.py
│       ├── test_ingest.py
│       ├── test_cluster.py
│       ├── test_rank.py
│       ├── test_storage.py
│       ├── test_analyze.py
│       ├── test_server.py
│       └── test_digest_schema.py
└── web/
    ├── package.json
    ├── vite.config.ts
    ├── index.html
    ├── public/
    │   └── data/                      # Local dev / exported digest.json target
    ├── src/
    │   ├── main.ts
    │   ├── App.svelte
    │   ├── app.css                    # Editorial typography, light/dark CSS variables, Bangla rules
    │   ├── lib/
    │   │   ├── types.ts               # TypeScript mirror of digest.json v1
    │   │   ├── api.ts                 # digest.json loader + /api/status + /api/refresh client
    │   │   └── filters.ts             # Pure filtering, Blindspot sorting & search helpers
    │   └── components/
    │       ├── Header.svelte          # BST timestamp, EN|বাংলা toggle, theme, Health pill, Refresh
    │       ├── FilterBar.svelte       # Top Stories|Blindspots tabs, topics, perspective, search
    │       ├── HeroCard.svelte        # Lead #1 story spotlight
    │       ├── StoryCard.svelte       # Bilingual card, score popover, framing diff, sources toggle
    │       ├── PerspectiveBar.svelte  # Ground News–style segmented perspective/language bar
    │       ├── SourcesDrawer.svelte   # Original Bangla & English headlines + Front Page rank pills
    │       └── HealthModal.svelte     # Per-portal sync diagnostics table
    └── tests/
        ├── filters.test.ts
        └── components.test.ts
```

---

## 3. Portal Registry & Configuration (`config/sources.yaml`)

### 3.1 Orthogonal Portal Taxonomy
Instead of forcing Bangladeshi media into rigid Western Left/Right labels, each portal carries two independent, user-editable classifications in `config/sources.yaml`:

1. **`category`** *(objective format/publication type)*:
   - `bangla_daily`
   - `english_daily`
   - `business`
   - `online_portal`
   - `state_wire`
   - `independent`
2. **`perspective`** *(editable editorial/institutional grouping with UI labels & color token)*:
   - `mainstream_liberal` — Mainstream Broadsheet / Civic (`মূলধারা / নাগরিক`)
   - `corporate_mainstream` — Corporate / Conglomerate Mainstream (`কর্পোরেট মূলধারা`)
   - `conservative_right` — Conservative / Nationalist-Religious (`রক্ষণশীল / ডানপন্থী`)
   - `business_economic` — Business & Markets (`ব্যবসা ও অর্থনীতি`)
   - `state_official` — State / Official Wire (`রাষ্ট্রীয় সংবাদ সংস্থা`)
   - `independent_critical` — Independent / Investigative (`স্বাধীন / অনুসন্ধানী`)

Users can rename perspectives, reassign outlets, add new outlets, adjust `weight` (`0.5` to `1.5`), or toggle `enabled: false` directly in `config/sources.yaml` without touching Python or Svelte code.

### 3.2 Starter Roster (18 Feeds across 17 News Organizations)

| # | ID | Portal Name | Language | Category | Perspective | Default Weight |
|---|---|---|---|---|---|---|
| 1 | `prothom_alo` | Prothom Alo | `bn` | `bangla_daily` | `mainstream_liberal` | `1.3` |
| 2 | `samakal` | Samakal | `bn` | `bangla_daily` | `corporate_mainstream` | `1.1` |
| 3 | `kaler_kantho` | Kaler Kantho | `bn` | `bangla_daily` | `corporate_mainstream` | `1.1` |
| 4 | `jugantor` | Jugantor | `bn` | `bangla_daily` | `corporate_mainstream` | `1.1` |
| 5 | `ittefaq` | Daily Ittefaq | `bn` | `bangla_daily` | `mainstream_liberal` | `1.1` |
| 6 | `bonik_barta` | Bonik Barta | `bn` | `business` | `business_economic` | `1.1` |
| 7 | `naya_diganta` | Naya Diganta | `bn` | `bangla_daily` | `conservative_right` | `1.0` |
| 8 | `dhaka_post` | Dhaka Post | `bn` | `online_portal` | `corporate_mainstream` | `1.0` |
| 9 | `bangla_tribune` | Bangla Tribune | `bn` | `online_portal` | `mainstream_liberal` | `1.0` |
| 10 | `bdnews24_bn` | bdnews24 (Bangla) | `bn` | `online_portal` | `mainstream_liberal` | `1.1` |
| 11 | `daily_star` | The Daily Star | `en` | `english_daily` | `mainstream_liberal` | `1.3` |
| 12 | `dhaka_tribune` | Dhaka Tribune | `en` | `english_daily` | `mainstream_liberal` | `1.1` |
| 13 | `new_age` | New Age | `en` | `english_daily` | `independent_critical` | `1.1` |
| 14 | `tbs_news` | The Business Standard | `en` | `business` | `business_economic` | `1.2` |
| 15 | `financial_express` | The Financial Express | `en` | `business` | `business_economic` | `1.0` |
| 16 | `bdnews24_en` | bdnews24 (English) | `en` | `online_portal` | `mainstream_liberal` | `1.1` |
| 17 | `bss_news` | BSS (Bangladesh Sangbad Sangstha) | `en` | `state_wire` | `state_official` | `1.1` |
| 18 | `netra_news` | Netra News | `en` | `independent` | `independent_critical` | `1.1` |

*Note on `org_group`:* `bdnews24_bn` and `bdnews24_en` share `org_group: "bdnews24"` so the importance scorer does not double-count two language editions of the same newsroom as two independent outlets while still rewarding bilingual reach.

### 3.3 Configuration Schema (`config/sources.yaml`)

```yaml
llm:
  embedding_model: gemini-embedding-2
  primary_model: gemini-4-neon
  fallback_model: gemini-4-hydrogen
  max_clusters_to_analyze: 25
  max_blindspots_to_analyze: 5
  batch_size: 6
  timeout_seconds: 45
  embedding_similarity_threshold: 0.78

ranking:
  active_window_hours: 36
  weights:
    breadth: 0.35
    diversity: 0.20
    prominence: 0.20
    recency: 0.15
    impact: 0.10
  recency_half_life_hours: 12
  burst_window_hours: 2
  burst_min_sources: 3
  low_value_multiplier: 0.55

perspectives:
  mainstream_liberal:
    label_en: "Mainstream Civic"
    label_bn: "মূলধারা (নাগরিক)"
    color: "#2563eb"
  corporate_mainstream:
    label_en: "Corporate Mainstream"
    label_bn: "কর্পোরেট মূলধারা"
    color: "#0d9488"
  conservative_right:
    label_en: "Conservative"
    label_bn: "রক্ষণশীল"
    color: "#d97706"
  business_economic:
    label_en: "Business & Markets"
    label_bn: "ব্যবসা ও অর্থনীতি"
    color: "#7c3aed"
  state_official:
    label_en: "State Wire"
    label_bn: "রাষ্ট্রীয় সংস্থা"
    color: "#475569"
  independent_critical:
    label_en: "Independent"
    label_bn: "স্বাধীন ও অনুসন্ধানী"
    color: "#dc2626"

sources:
  - id: prothom_alo
    name: "Prothom Alo"
    name_bn: "প্রথম আলো"
    org_group: "prothom_alo"
    language: bn
    category: bangla_daily
    perspective: mainstream_liberal
    weight: 1.3
    enabled: true
    rss_urls:
      - "https://www.prothomalo.com/feed"
    homepage_url: "https://www.prothomalo.com/"
    homepage_selectors:
      headline_links: "h1 a, h2 a, h3 a"
      max_leads: 15
    fetch_lead_snippet: true
```

#### Environment Overrides
- `GEMINI_API_KEY`: Required for Gemini embeddings and analysis; if unset, pipeline automatically logs a notice and executes in `--no-llm` mode.
- `BDNEWS_NO_LLM`: `"1"` or `"true"` forces `--no-llm` mode.
- `BDNEWS_PRIMARY_MODEL`: Overrides `llm.primary_model` (default `gemini-4-neon`).
- `BDNEWS_FALLBACK_MODEL`: Overrides `llm.fallback_model` (default `gemini-4-hydrogen`).

---

## 4. Ingestion & Normalization (`bdnews.ingest`)

### 4.1 Three-Tier Resilient Fetch Strategy
Bangladeshi news portals vary widely in RSS reliability, date formatting, and bot protection. Each enabled source executes independently through three tiers:

1. **Tier 1 — RSS / Atom / News Sitemap (Primary):**
   - Async `httpx.AsyncClient` sends stored `ETag` and `If-Modified-Since` headers from SQLite (`source_runs` / feed state).
   - `304 Not Modified` short-circuits immediately with zero parse cost.
   - `feedparser` parses entries, extracting title, link, summary/description, author/section tags, and published timestamp.
2. **Tier 2 — Homepage Lead Extractor (Prominence Signal + RSS Fallback):**
   - Fetches `homepage_url` using `homepage_selectors.headline_links` (`BeautifulSoup` + `lxml`) to extract the top `1..max_leads` (default 15) front-page links and assigns `homepage_rank = 1, 2, ..., N`.
   - Matches homepage URLs back onto Tier-1 entries to attach `homepage_rank` (identifying hero lead stories across portals) and inserts any front-page articles missing from RSS—acting as a complete fallback if a portal's RSS feed is down or stale.
3. **Tier 3 — On-Demand Lead Snippet Fetch (`snippet.py`):**
   - Only invoked if an article has neither a meaningful RSS summary (`< 40` characters after stripping HTML) nor a cached snippet in SQLite, and `fetch_lead_snippet: true`.
   - Caps per-source snippet fetches to top 10 new/lead items per run to stay polite, runs `trafilatura.extract(..., include_comments=False, include_tables=False)` in a worker thread, and keeps only the first 400 characters (cleanly truncated at word boundary).

### 4.2 Concurrency, Politeness & Failure Isolation
- **Concurrency:** Global `asyncio.Semaphore(6)` across all HTTP fetches, plus a per-domain `asyncio.Semaphore(1)` with a 400ms polite delay between requests to the same host.
- **Timeouts & Headers:** Connect timeout `5s`, read timeout `15s`, max redirects `5`, descriptive User-Agent (`BDNewsLens/1.0 (+local-aggregator)`), `Accept-Language: bn,en-US;q=0.9,en;q=0.8`.
- **Per-Source Isolation:** Every portal task runs inside a `try/except` boundary (`asyncio.gather(..., return_exceptions=True)`). One portal returning HTTP 403/Cloudflare challenge, timing out, or serving malformed XML never aborts the pipeline run.
- **Health Classification:** Every portal logs a status into `source_runs`:
  - `ok`: Feed and/or homepage succeeded and parsed cleanly.
  - `partial`: One tier failed (e.g. RSS 403) while the fallback tier (homepage) succeeded, or partial snippet errors occurred.
  - `timeout`: Request timed out.
  - `blocked`: HTTP 403 / 429 / Cloudflare challenge detected.
  - `parse_error`: Invalid XML/HTML or zero extractable links.
  - `disabled`: Marked `enabled: false` in `sources.yaml`.

### 4.3 Text, URL & Date Normalization (`normalize.py`)
1. **Bangla & English Unicode Hygiene:**
   - Normalize text with `unicodedata.normalize("NFC", text)` (critical so decomposed Bangla vowel signs/chandrabindu normalize consistently).
   - **Preserve `U+200D` (ZWJ) and `U+200C` (ZWNJ)** because Bangla conjuncts (such as র-ফলা / য-ফলা ligature forms like `র‍্যাব` or `হ‍্যাঁ`) depend on them to render properly.
   - Strip zero-width spaces (`U+200B`), BOM (`U+FEFF`), soft hyphens, HTML entities (`html.unescape`), and collapse repeated whitespace.
2. **URL Canonicalization:**
   - Validate scheme strictly (`http` or `https` only; reject `javascript:`, `data:`, etc.).
   - Lowercase scheme and host; normalize `m.` mobile subdomains only where safe or preserve exact path; strip tracking parameters (`utm_*`, `fbclid`, `gclid`, `mc_cid`, `mc_eid`, `ref`, `amp`), strip `#fragment`, and strip trailing `/` (unless path is `/`).
   - Compute `id = sha256(canonical_url)[:24]`.
3. **BST & Bangla Date Parsing:**
   - Convert Bangla digits (`০–৯`) to ASCII (`0–9`) and map Gregorian-in-Bangla month names (e.g., `জানুয়ারি`, `ফেব্রুয়ারি`, ..., `নভেম্বর`, `ডিসেম্বর` and common spelling variants like `জানুয়ারী`, `ফেব্রুয়ারী`, `আগষ্ট`) as well as relative strings (`১ ঘণ্টা আগে`, `2 hours ago`, `আজ`, `গতকাল`).
   - Naive timestamps from `.bd` portals default to **`Asia/Dhaka` (`UTC+06:00`)**, then convert to canonical UTC ISO-8601 (`YYYY-MM-DDTHH:MM:SSZ`) for storage and math; if a homepage-only article has no parseable date, fall back to `fetched_at`.

---

## 5. Data Storage & `digest.json` Contract

### 5.1 SQLite Schema (`data/news.db`)
Initialized with `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;`:

```sql
CREATE TABLE IF NOT EXISTS articles (
    id              TEXT PRIMARY KEY,          -- sha256(canonical_url)[:24]
    source_id       TEXT NOT NULL,
    org_group       TEXT NOT NULL,
    language        TEXT NOT NULL CHECK (language IN ('bn', 'en')),
    url             TEXT NOT NULL UNIQUE,
    title           TEXT NOT NULL,
    snippet         TEXT NOT NULL DEFAULT '',
    section         TEXT,
    homepage_rank   INTEGER,                   -- 1..15 when featured on homepage, else NULL
    published_at    TEXT NOT NULL,             -- UTC ISO-8601
    fetched_at      TEXT NOT NULL,             -- UTC ISO-8601
    last_seen_at    TEXT NOT NULL              -- Updated on re-appearance
);
CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_source ON articles(source_id, published_at DESC);

CREATE TABLE IF NOT EXISTS embeddings (
    article_id      TEXT PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE,
    model           TEXT NOT NULL,             -- e.g. 'gemini-embedding-2'
    dims            INTEGER NOT NULL,
    vector          BLOB NOT NULL,             -- float32 little-endian bytes (L2-normalized)
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cluster_analyses (
    cache_key       TEXT PRIMARY KEY,          -- sha256(model + '|' + sorted article ids)
    model           TEXT NOT NULL,
    cluster_hash    TEXT NOT NULL,             -- sha256(sorted article ids)
    payload_json    TEXT NOT NULL,             -- Validated Gemini cluster analysis JSON
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_runs (
    run_id          TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    status          TEXT NOT NULL,             -- ok|partial|timeout|blocked|parse_error|disabled
    articles_found  INTEGER NOT NULL DEFAULT 0,
    new_articles    INTEGER NOT NULL DEFAULT 0,
    etag            TEXT,
    last_modified   TEXT,
    latency_ms      INTEGER NOT NULL DEFAULT 0,
    error_message   TEXT,
    checked_at      TEXT NOT NULL,
    PRIMARY KEY (run_id, source_id)
);
```

#### Retention & Pruning
At the end of each successful pipeline run:
- Delete `articles` older than **7 days** (which cascades to `embeddings`).
- Delete `cluster_analyses` older than **14 days**.
- Keep only the most recent **100** `run_id` batches in `source_runs` (preserving latest `etag` / `last_modified` per `source_id`).

### 5.2 Export Contract (`digest.json` Schema v1)
Exported atomically to `<export_dir>/digest.json` and `<export_dir>/archive/YYYY-MM-DD.json`:

```json
{
  "schema_version": 1,
  "generated_at": "2026-11-25T08:45:00Z",
  "generated_at_bst": "2026-11-25 14:45 BDT",
  "llm_mode": "full",
  "models_used": {
    "embedding": "gemini-embedding-2",
    "analysis": "gemini-4-neon"
  },
  "stats": {
    "sources_total": 18,
    "sources_synced": 16,
    "articles_in_window": 412,
    "stories_total": 94,
    "stories_analyzed": 28,
    "blindspots_count": 6,
    "api_calls_made": 4,
    "cache_hits": 19
  },
  "perspectives_meta": {
    "mainstream_liberal": {
      "label_en": "Mainstream Civic",
      "label_bn": "মূলধারা (নাগরিক)",
      "color": "#2563eb"
    }
  },
  "source_health": [
    {
      "source_id": "prothom_alo",
      "name": "Prothom Alo",
      "name_bn": "প্রথম আলো",
      "language": "bn",
      "perspective": "mainstream_liberal",
      "status": "ok",
      "articles_found": 28,
      "new_articles": 6,
      "latency_ms": 420,
      "error_message": null
    }
  ],
  "stories": [
    {
      "cluster_id": "c_8f41b2c9d012",
      "rank": 1,
      "importance_score": 87.4,
      "score_breakdown": {
        "breadth": 31.2,
        "diversity": 18.5,
        "prominence": 17.8,
        "recency": 12.9,
        "impact": 7.0
      },
      "topic": "Economy",
      "is_blindspot": false,
      "blindspot_type": null,
      "blindspot_label_en": null,
      "blindspot_label_bn": null,
      "headline_en": "Central bank tightens policy rate amid inflation pressure",
      "headline_bn": "মূল্যস্ফীতির চাপে নীতি সুদহার বাড়াল বাংলাদেশ ব্যাংক",
      "summary_en": "Bangladesh Bank raised its benchmark policy rate by 50 basis points on Wednesday to curb persistent food inflation. Business outlets emphasized borrowing-cost risks for SMEs, while mainstream dailies led with consumer price relief.",
      "summary_bn": "খাদ্য মূল্যস্ফীতি নিয়ন্ত্রণে বুধবার নীতি সুদহার ৫০ বেসিস পয়েন্ট বাড়িয়েছে বাংলাদেশ ব্যাংক। ব্যবসায়িক সংবাদমাধ্যমগুলো ক্ষুদ্র উদ্যোক্তাদের ঋণের খরচ বাড়ার ঝুঁকিকে গুরুত্ব দিয়েছে, আর মূলধারার দৈনিকগুলো ভোক্তা পর্যায়ে স্বস্তির দিকটি সামনে এনেছে।",
      "framing_en": [
        "The Business Standard & Bonik Barta foreground higher working-capital costs for garment exporters and SMEs.",
        "Prothom Alo & The Daily Star highlight household food inflation targets and IMF policy alignment.",
        "BSS frames the decision strictly around central bank governor remarks on reserve stability."
      ],
      "framing_bn": [
        "দ্য বিজনেস স্ট্যান্ডার্ড ও বণিক বার্তা তৈরি পোশাক ও ক্ষুদ্র শিল্পের ঋণ ব্যয় বৃদ্ধির ঝুঁকিকে প্রাধান্য দিয়েছে।",
        "প্রথম আলো ও দ্য ডেইলি স্টার মূল্যস্ফীতি নিয়ন্ত্রণ ও আইএমএফের শর্ত পূরণের দিকটি সামনে এনেছে।",
        "বাসস কেন্দ্রীয় ব্যাংকের গভর্নরের রিজার্ভ স্থিতিশীলতার বক্তব্যকে মূল কেন্দ্রবিন্দু করেছে।"
      ],
      "latest_published_at": "2026-11-25T08:15:00Z",
      "coverage": {
        "article_count": 9,
        "unique_orgs": 8,
        "bangla_count": 5,
        "english_count": 4,
        "by_perspective": {
          "mainstream_liberal": 4,
          "business_economic": 3,
          "corporate_mainstream": 1,
          "state_official": 1
        }
      },
      "articles": [
        {
          "id": "a19d0f2a31c90b11",
          "source_id": "prothom_alo",
          "source_name": "Prothom Alo",
          "source_name_bn": "প্রথম আলো",
          "language": "bn",
          "perspective": "mainstream_liberal",
          "title": "মূল্যস্ফীতি কমাতে নীতি সুদহার আরও বাড়াল বাংলাদেশ ব্যাংক",
          "snippet": "খাদ্য ও নিত্যপণ্যের বাজার নিয়ন্ত্রণে আনতে বুধবার নতুন মুদ্রানীতি ঘোষণা...",
          "url": "https://www.prothomalo.com/business/...",
          "published_at": "2026-11-25T08:10:00Z",
          "homepage_rank": 1
        }
      ]
    }
  ]
}
```

*`llm_mode` enum values:* `"full"` (`gemini-4-neon`), `"fallback_model"` (`gemini-4-hydrogen`), `"no_llm"` (non-LLM mode or quota exhausted).

---

## 6. Clustering, Importance Scoring, Blindspots & Gemini Analysis (`bdnews.pipeline`)

### 6.1 Cross-Lingual Event Clustering (`cluster.py`)
Clustering operates over all articles in SQLite whose `published_at` is within the rolling **36-hour active window** (`ranking.active_window_hours`).

#### Primary Mode (Gemini Embeddings)
1. Query `embeddings` for articles in the active window missing a `gemini-embedding-2` vector.
2. Embed only uncached articles in batches of up to 100 items using `client.models.embed_content` with `model="gemini-embedding-2"` and `task_type="CLUSTERING"`. Input text per article: `"{title}\n{snippet[:240]}"`. L2-normalize vectors and persist as `float32` blobs in SQLite.
3. Run **average-linkage agglomerative clustering** (`sklearn.cluster.AgglomerativeClustering` with `metric="cosine"`, `linkage="average"`, `distance_threshold = 1.0 - 0.78 = 0.22`), with two hard anti-chaining safeguards:
   - Never merge two articles whose publication timestamps differ by more than **48 hours** (prevents recurring daily themes like traffic or weather from chaining across days).
   - Post-merge validation: ensure minimum pairwise cosine similarity within a cluster is `>= 0.68`; split outliers into singleton/smaller clusters if exceeded.

#### Fallback Mode (`--no-llm` or embedding failure)
When `--no-llm` is set, `GEMINI_API_KEY` is missing, or `gemini-embedding-2` fails:
1. Build within-language character/word TF-IDF cosine matrices (separate vectorizers for `bn` and `en` using character n-grams `3..5` + word unigrams to tolerate Bangla inflectional suffixes). Merge same-language pairs with cosine `>= 0.42`.
2. Merge cross-lingual pairs via a curated bilingual Bangladesh entity glossary (`pipeline/glossary.py`, ~90 key entities such as `Bangladesh Bank ↔ বাংলাদেশ ব্যাংক`, `Election Commission ↔ নির্বাচন কমিশন`, `NBR ↔ এনবিআর`, `Rohingya ↔ রোহিঙ্গা`, `Dhaka Elevated Expressway ↔ ঢাকা এলিভেটেড এক্সপ্রেসওয়ে`, key ministries, major districts, and sporting events) combined with shared numeric tokens (dollar/taka amounts, percentages, dates) when Jaccard overlap of matched canonical tokens `>= 0.55` within a 24-hour window.
3. Enforce the same 48-hour max time span safeguard.

### 6.2 Transparent Importance Ranking (`rank.py`)
Each cluster is scored on a `0.0 – 100.0` scale using five explicit sub-scores whose weights sum to `1.00`:

| Signal | Weight | Max Points | Formula & Intuition |
|---|---|---|---|
| **Outlet Breadth** | `0.35` | `35.0` | Sum distinct `org_group` weights (so `bdnews24_bn` + `bdnews24_en` count once as `max(weights)`), capped logarithmically/saturating around weighted sum `8.0`: `35 * min(1.0, log1p(weighted_org_sum) / log1p(8.0))`. |
| **Perspective & Bilingual Spread** | `0.20` | `20.0` | `12 * min(1.0, (unique_perspectives - 1) / 3.0)` + `8.0` if cluster includes **both** `bn` and `en` articles (rewards stories transcending the Bangla/English divide). |
| **Front-Page Prominence** | `0.20` | `20.0` | Let `best_rank = min(homepage_rank)` across articles (if any), and `lead_count` = number of outlets placing the story in top 5. `20 * min(1.0, (0.6 * (16 - best_rank) / 15.0) + (0.4 * min(1.0, lead_count / 4.0)))`. `0.0` if never on homepage. |
| **Recency & Burst Velocity** | `0.15` | `15.0` | Exponential decay on `age_hours` since latest article (`half_life = 12h`): `11 * (0.5 ** (age_hours / 12.0))` + **`4.0` burst bonus** if `>= 3` distinct `org_group`s published within a 2-hour window in the last 6 hours. |
| **Impact & Quality** | `0.10` | `10.0` | In LLM mode: `10 * ((significance - 1) / 4.0)` where Gemini rates `significance ∈ [1..5]`. In `--no-llm` mode: heuristic default `5.0` (`+2.0` if National/Economy/Governance keywords match, `-2.0` for lifestyle/clickbait patterns). |

- **Low-Value Demotion:** If Gemini flags `is_low_value = true` (celebrity gossip, viral social fluff, promo/advertorial, routine horoscope/lottery), multiply the final total score by `ranking.low_value_multiplier` (`0.55`), keeping hard news prioritized at the top.

### 6.3 Deterministic Blindspot Detection
Blindspots are computed deterministically (identical in full LLM and `--no-llm` modes) for clusters with `article_count >= 2` OR `best_homepage_rank <= 3`:
1. **`single_perspective`** (`"Single Perspective"` / `"একক দৃষ্টিভঙ্গি"`): `>= 80%` of covering organizations share a single `perspective` bucket (and `unique_orgs >= 2`), e.g., covered heavily by `business_economic`, `conservative_right`, or `independent_critical` outlets while ignored elsewhere.
2. **`bangla_only`** (`"Bangla Press Only"` / `"শুধু বাংলা সংবাদমাধ্যম"`): `unique_orgs >= 3`, `bangla_count >= 3`, and `english_count == 0` (major vernacular story absent from English dailies).
3. **`english_only`** (`"English Press Only"` / `"শুধু ইংরেজি সংবাদমাধ্যম"`): `unique_orgs >= 2` (or `best_homepage_rank <= 3`), `english_count >= 2`, and `bangla_count == 0` (major English-press story absent from Bangla portals).

If multiple conditions match, priority order is `single_perspective` → `bangla_only` → `english_only`.

### 6.4 Batched Gemini Framing Analysis & Fallback Chain (`analyze.py`)

#### Selection & Cluster-Hash Cache
1. Select the top **25** clusters by provisional score (all signals except LLM impact), plus up to **5** highest-scoring `is_blindspot` clusters not already in the top 25 (`max 30` clusters total).
2. For each selected cluster, compute `cluster_hash = sha256("|".join(sorted(article_ids)))`.
3. Look up `(primary_model, cluster_hash)` in `cluster_analyses`. Cache hits bypass Gemini completely (**0 API calls** for unchanged clusters across consecutive runs).

#### Batched Structured Output
Uncached clusters are grouped into batches of **`batch_size = 6`** (typically **1–4 API calls** per run) using `google-genai` structured JSON output (`response_schema` backed by Pydantic):

```python
class ClusterAnalysisItem(BaseModel):
    cluster_id: str
    headline_en: str = Field(description="Concise, neutral English headline (<= 14 words)")
    headline_bn: str = Field(description="Natural journalistic Bangla headline (<= 14 words)")
    summary_en: str = Field(description="2 factual sentences summarizing the event and key figures")
    summary_bn: str = Field(description="Natural Bangla 2-sentence factual summary")
    topic: Literal[
        "Politics", "Governance", "Economy", "Foreign Affairs",
        "Law & Order", "Society", "Tech & Education", "Sports", "Other"
    ]
    significance: int = Field(ge=1, le=5)
    is_low_value: bool
    framing_en: list[str] = Field(
        description="2-3 concrete bullets citing named outlets and how their angles/headlines differ"
    )
    framing_bn: list[str] = Field(
        description="2-3 concrete Bangla bullets citing the named outlets and framing differences"
    )
```

#### Prompt Grounding Rules
- Only report facts explicitly present in the provided headlines, snippets, and outlet perspective labels—never invent statistics, quotes, or background events.
- Framing bullets must name specific outlets from the cluster (e.g., *Prothom Alo*, *The Business Standard*, *Naya Diganta*, *BSS*) and describe observable angle differences (headline focus, economic vs. civic framing, official statement emphasis vs. critical scrutiny).
- If all articles in a cluster share virtually identical wire text (e.g., identical BSS copy), explicitly state that outlets carried uniform wire/statement framing rather than fabricating differences.
- Bangla text must read as natural Bangladeshi print journalism, not literal word-for-word English translation.

#### Strict 3-Tier Degradation Chain
1. **Primary (`gemini-4-neon`):** Up to 2 retries with exponential backoff (`2s`, `5s`) for transient 5xx/network errors. On `429 RESOURCE_EXHAUSTED`, quota errors, or persistent failure after retries, immediately fall back for the remainder of the run.
2. **Fallback (`gemini-4-hydrogen`):** Re-checks SQLite cache under `gemini-4-hydrogen`, then processes remaining uncached clusters. Sets `digest.llm_mode = "fallback_model"`.
3. **Degraded (`--no-llm` / quota exhausted):** If `gemini-4-hydrogen` also fails (or `--no-llm` / missing `GEMINI_API_KEY`), reuses any valid cached analyses already in SQLite or assigns:
   - `headline_en` = highest-weight English article title (or `null` if Bangla-only).
   - `headline_bn` = highest-weight Bangla article title (or `null` if English-only).
   - `summary_en = null`, `summary_bn = null`, `framing_en = []`, `framing_bn = []`, heuristic `topic`, and sets `digest.llm_mode = "no_llm"`.

### 6.5 Atomic Snapshot Export (`runner.py`)
`digest.json` and `archive/YYYY-MM-DD.json` are written to a hidden temporary file in the same directory (`digest.json.tmp.<pid>`) and swapped into place with `os.replace()` so neither a concurrent browser fetch during local refresh nor a failing run ever leaves corrupt or half-written JSON.

---

## 7. Dashboard UI (`web/` — Svelte 5 + Vite)

### 7.1 Visual Direction & Bilingual Typography
- **Editorial Aesthetics:** Clean broadsheet-inspired layout with warm paper light mode (`#faf9f6` surface, `#141413` ink, `#ffffff` cards) and high-contrast slate dark mode (`#111317` surface, `#f3f4f6` ink, `#1a1d24` cards), persisted in `localStorage`.
- **Bangla Script Legibility:**
  - Load `Noto Serif Bengali` + `Hind Siliguri` alongside editorial Latin fonts (`Newsreader` / `Inter` / system fallback).
  - Apply `lang="bn"` to Bangla headline/summary/source blocks, with relaxed `line-height: 1.65` and slightly increased font sizing (`+1px` relative to Latin body) so Bangla vowel signs (*kar*) and conjunct ligatures never clip vertically.

### 7.2 Component Layout & Interactions
1. **Top Control Bar (`Header.svelte`):**
   - App title (**BD News Lens** / **বিডি নিউজ লেন্স**) + last synced timestamp in **BDT (`Asia/Dhaka`)**.
   - One-click **`EN | বাংলা`** language pill: switches synthesized headlines, summaries, framing bullets, topic labels, and perspective labels instantly. (If a story in `--no-llm` mode lacks a native headline in the selected language, gracefully falls back to its available original-language headline with a subtle `[BN]` / `[EN]` tag.)
   - **Theme Toggle** (Light / Dark).
   - **Source Health Pill** (e.g., `16/18 synced`): turns amber if any portals failed/timed out; clicking opens `HealthModal.svelte` showing per-portal status, latency, and error reason.
   - **Refresh Now Button (Local Mode Only):** Visible only when `GET /api/status` confirms `mode === "local"`. Shows spinner + live pipeline stage (`Ingesting portals...`, `Clustering...`, `Analyzing with Gemini...`).
2. **Filter & Navigation Bar (`FilterBar.svelte`):**
   - Primary view tabs: **`Top Stories`** (ranked by `importance_score`) and **`Blindspots`** (shows count badge, sorted by importance among `is_blindspot === true`).
   - Topic pills (`All`, `Politics`, `Governance`, `Economy`, `Foreign Affairs`, `Law & Order`, `Society`, `Tech & Education`, `Sports`).
   - Perspective dropdown/pills (populated dynamically from `digest.perspectives_meta` so `sources.yaml` edits reflect automatically in the UI).
   - Instant client-side keyword search (matches EN + BN synthesized headlines, summaries, and all underlying source article titles).
   - Subtle status notice banner when `llm_mode === "fallback_model"` (`"Analyzed using fallback model gemini-4-hydrogen"`) or `"no_llm"` (`"Non-LLM mode — showing multi-source clusters and native headlines without AI summaries"`).
3. **Lead Hero & Story Stream (`HeroCard.svelte` & `StoryCard.svelte`):**
   - `#1` story renders as a prominent `HeroCard` with expanded framing view; stories `#2..N` render in a clean scannable stream (paginated/show-more in batches of 25).
   - **Importance Score Badge:** Shows e.g. `87` with a hover/click breakdown popover displaying the 5 exact signal contributions (`Breadth`, `Perspective/Bilingual Spread`, `Front Page`, `Recency`, `Impact`).
   - **Blindspot Badge:** Distinct callout tag (`Single Perspective`, `Bangla Press Only`, or `English Press Only` / Bangla equivalents).
   - **`PerspectiveBar.svelte`:** Segmented horizontal bar colored by `perspectives_meta[id].color` plus compact chip (`5 বাংলা · 4 EN · 4 perspectives`).
   - **Framing Comparison Block:** Renders `framing_en` / `framing_bn` bullets when non-empty; cleanly omitted (zero empty boxes) in `--no-llm` mode.
   - **`SourcesDrawer.svelte`:** Expandable list showing every underlying article's **original untranslated Bangla/English headline**, outlet name, perspective color dot, relative timestamp, `Front Page #1` badge when `homepage_rank <= 5`, and external link (`target="_blank" rel="noopener noreferrer"`).

---

## 8. Error Handling, Security & Testing Strategy

### 8.1 Security & Hygiene
- **Secret Isolation:** `GEMINI_API_KEY` is read strictly by the Python backend via environment / `.env` (`.env` is git-ignored) or GitHub Actions Secrets. It is never bundled into `web/dist/` or written into `digest.json`.
- **Local Binding:** `bdnews serve` binds strictly to `127.0.0.1` by default so `/api/refresh` is not exposed to LAN peers.
- **XSS Prevention:** All scraped titles, snippets, and LLM strings are rendered strictly via Svelte text interpolation (never `{@html}`). Outbound article `href` links are validated in both Python normalization and the frontend `safeUrl()` helper to permit only `http:` and `https:` schemes.

### 8.2 Testing & Verification Plan
Every backend and frontend test suite must pass **100% offline and deterministically** (zero live network requests or real Gemini API calls during `pytest` / `vitest`):

#### Backend Test Suite (`backend/tests/`, `uv run pytest`)
- `test_normalize.py`:
  - Preserves Bangla `ZWJ`/`ZWNJ` conjuncts while removing BOM/zero-width spaces.
  - Parses Bangla numerals, Bangla month names, naive BDT timestamps, and relative strings to UTC ISO-8601.
  - Strips `utm_*`, `fbclid`, `#fragments`, and rejects non-HTTP(S) URLs.
- `test_ingest.py`:
  - Parses saved Bangla/English RSS/Atom fixtures and homepage HTML fixtures (`homepage_rank` extraction).
  - Verifies Tier-2 fallback when RSS returns 500/403, `304 Not Modified` handling, and that one portal timing out/raising never breaks sibling portals (`source_health` records failure accurately).
- `test_cluster.py`:
  - Verifies L2-normalized embedding clustering merges cross-lingual Bangla + English vectors above `0.78` and refuses merges past the 48-hour max time span safeguard.
  - Verifies `--no-llm` fallback clusters same-language stories via TF-IDF and cross-lingual pairs via the bilingual BD glossary (`glossary.py`).
- `test_rank.py`:
  - Verifies all 5 scoring components add to `0–100`, `org_group` deduplication prevents `bdnews24_bn` + `bdnews24_en` breadth double-counting, burst bonus triggers properly, `is_low_value` applies `0.55x` multiplier, and Blindspot conditions trigger accurately.
- `test_storage.py`:
  - Tests SQLite WAL setup, article upsert + `homepage_rank` preservation, `embeddings` binary roundtrip, `cluster_analyses` cache hits, and 7-day / 14-day retention pruning.
- `test_analyze.py`:
  - Mocks `google-genai` client to verify cluster-hash caching (unchanged clusters make 0 calls), batched structured output parsing, and exact fallback chain: `gemini-4-neon` (429/error) → `gemini-4-hydrogen` (`llm_mode = "fallback_model"`) → `--no-llm` (`llm_mode = "no_llm"`).
- `test_server.py`:
  - Uses FastAPI `TestClient` to verify `GET /api/status`, `POST /api/refresh` `202` + `409 Conflict` single-flight concurrency lock, and atomic `digest.json` output.
- `test_digest_schema.py`:
  - Runs the full offline end-to-end fixture pipeline (`ingest` mocked with fixtures → `cluster` → `rank` → `analyze` mocked) and validates the generated `digest.json` against the Pydantic `DigestV1` schema.

#### Frontend Test Suite (`web/tests/`, `npm test` + `npm run build`)
- `filters.test.ts`: Tests `Top Stories` vs `Blindspots` mode, topic/perspective filtering, bilingual keyword search across EN+BN fields, and missing-language headline fallback.
- `components.test.ts`: Tests `EN | বাংলা` switching, `--no-llm` graceful rendering (omitting empty framing blocks without errors), and local-mode vs static-mode detection from mocked `fetch('/api/status')`.
- `npm run build`: Verifies clean TypeScript compilation and Vite production bundle build with zero errors.
