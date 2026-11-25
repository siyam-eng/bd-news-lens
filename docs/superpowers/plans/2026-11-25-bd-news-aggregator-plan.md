# BD News Lens — Implementation Plan

**Date:** 2026-11-25  
**Design Spec:** [2026-11-25-bd-news-aggregator-design.md](../specs/2026-11-25-bd-news-aggregator-design.md)  
**Target Workspace:** `/home/siyam/Work/news-aggregator`

---

## Execution Overview & Milestone Dependency Graph

This plan breaks the implementation of **BD News Lens** (`bdnews`) into **7 TDD-ordered milestones**. Every milestone defines exact files, key interfaces, offline test cases, and a verification command that must pass before advancing.

```text
M1: Scaffolding, Config & Models
        │
        ▼
M2: Normalization & SQLite WAL Storage
        │
        ├────────────────────────────┐
        ▼                            ▼
M3: 3-Tier Ingestion Engine     M4: Clustering, Scoring & Blindspots
        │                            │
        └────────────┬───────────────┘
                     ▼
M5: Batched Gemini Analysis, Runner, CLI & FastAPI Server
                     │
                     ▼ (can start alongside M4/M5 using fixture digest.json)
M6: Svelte 5 + Vite Bilingual Editorial Dashboard
                     │
                     ▼
M7: GitHub Actions Cron, Live Portal Calibration & E2E Verification
```

**Execution Rules:**
- Write unit/integration tests alongside or ahead of each module (`pytest` / `vitest`).
- All automated tests in Milestones 1–6 must run **100% offline and deterministically** using saved Bangla/English fixtures and mocked HTTP/Gemini clients.
- Never hardcode model IDs, portal lists, or perspective tags inside Python or Svelte code—load them from `config/sources.yaml` (with documented env var overrides).

---

## Milestone 1: Project Scaffolding, Configuration & Domain Contracts

### Goal
Establish the repository structure, Python package metadata (`uv`), root configuration (`config/sources.yaml`), and validated Pydantic models for both config and the `digest.json` v1 export contract.

### Files to Create
- `.gitignore` — Exclude `.env`, `data/*.db*`, `backend/.venv/`, `__pycache__/`, `.pytest_cache/`, `web/node_modules/`, `web/dist/`, `web/public/data/*.json`, `web/public/data/archive/`.
- `.env.example` — Document `GEMINI_API_KEY=`, `BDNEWS_NO_LLM=0`, `BDNEWS_PRIMARY_MODEL=gemini-4-neon`, `BDNEWS_FALLBACK_MODEL=gemini-4-hydrogen`.
- `config/sources.yaml` — Full configuration containing:
  - `llm`: `embedding_model: gemini-embedding-2`, `primary_model: gemini-4-neon`, `fallback_model: gemini-4-hydrogen`, `max_clusters_to_analyze: 25`, `max_blindspots_to_analyze: 5`, `batch_size: 6`, `timeout_seconds: 45`, `embedding_similarity_threshold: 0.78`.
  - `ranking`: `active_window_hours: 36`, `weights` (`breadth: 0.35`, `diversity: 0.20`, `prominence: 0.20`, `recency: 0.15`, `impact: 0.10`), `recency_half_life_hours: 12`, `burst_window_hours: 2`, `burst_min_sources: 3`, `low_value_multiplier: 0.55`.
  - `perspectives`: All 6 buckets (`mainstream_liberal`, `corporate_mainstream`, `conservative_right`, `business_economic`, `state_official`, `independent_critical`) with `label_en`, `label_bn`, and hex `color`.
  - `sources`: All 18 starter Bangladeshi portal feeds across 17 news organizations (10 Bangla: `prothom_alo`, `samakal`, `kaler_kantho`, `jugantor`, `ittefaq`, `bonik_barta`, `naya_diganta`, `dhaka_post`, `bangla_tribune`, `bdnews24_bn`; 8 English: `daily_star`, `dhaka_tribune`, `new_age`, `tbs_news`, `financial_express`, `bdnews24_en`, `bss_news`, `netra_news`) with `org_group`, `rss_urls`, `homepage_url`, `homepage_selectors`, `weight`, and `fetch_lead_snippet`.
- `backend/pyproject.toml` — Python `>=3.12`, build backend `hatchling`, dependencies: `httpx`, `feedparser`, `beautifulsoup4`, `lxml`, `trafilatura`, `pyyaml`, `pydantic>=2`, `google-genai`, `numpy`, `scikit-learn`, `fastapi`, `uvicorn`, `typer`, `python-dotenv`; dev dependencies: `pytest`, `pytest-asyncio`, `respx`, `ruff`; script entrypoint `[project.scripts] bdnews = "bdnews.cli:app"`.
- `backend/src/bdnews/__init__.py`
- `backend/src/bdnews/config.py`:
  - `LLMConfig`, `RankingWeights`, `RankingConfig`, `PerspectiveMeta`, `HomepageSelectors`, `SourceConfig`, `AppConfig`.
  - `load_config(path: Path, env: Mapping[str, str] | None = None) -> AppConfig`.
  - Validators:
    - `RankingWeights` must sum to `1.0 ± 1e-6`.
    - Every `SourceConfig.perspective` must reference a key defined in `AppConfig.perspectives`.
    - `SourceConfig.org_group` defaults to `SourceConfig.id` if omitted.
    - Apply env overrides (`GEMINI_API_KEY`, `BDNEWS_NO_LLM`, `BDNEWS_PRIMARY_MODEL`, `BDNEWS_FALLBACK_MODEL`).
- `backend/src/bdnews/models.py`:
  - Internal domain models: `NormalizedArticle`, `Cluster`, `ScoreBreakdown`, `RankedCluster`, `SourceRunRecord`, `PipelineStage`.
  - Export schema models: `DigestV1`, `DigestModelsUsed`, `DigestStats`, `SourceHealthItem`, `StoryItem`, `DigestArticleItem`, `ClusterAnalysisItem` (for Gemini structured output).
- `backend/tests/test_config.py`

### Test Cases (`test_config.py`)
- Valid `config/sources.yaml` loads cleanly with all 18 sources and weights summing to `1.0`.
- Rejects `ranking.weights` that do not sum to `1.0`.
- Rejects a source referencing an undefined `perspective` key.
- Defaults `org_group` to `id` when omitted, while preserving explicit shared `org_group: "bdnews24"`.
- Env overrides (`BDNEWS_PRIMARY_MODEL`, `BDNEWS_FALLBACK_MODEL`, `BDNEWS_NO_LLM`) override YAML values cleanly.

### Verification Command
```bash
cd backend && uv sync && uv run pytest tests/test_config.py
```

---

## Milestone 2: Normalization & SQLite WAL Storage

### Goal
Implement rock-solid Bangla/English Unicode hygiene, URL canonicalization, BST/Bangla date parsing, and the SQLite WAL persistence layer (`NewsStore`) with retention pruning and embedding/analysis caches.

### Files to Create
- `backend/src/bdnews/ingest/__init__.py`
- `backend/src/bdnews/ingest/normalize.py`:
  - `normalize_text(text: str) -> str` — HTML unescape, `unicodedata.normalize("NFC", ...)`, strip `U+200B` (zero-width space), `U+FEFF` (BOM), soft hyphen `U+00AD`, and control characters **while explicitly preserving `U+200D` (ZWJ) and `U+200C` (ZWNJ)** so Bangla conjuncts (`র‍্যাব`, `হ‍্যাঁ`) render intact; collapse runs of whitespace.
  - `canonicalize_url(url: str, base_url: str | None = None) -> str` — Resolve relative URLs, strictly reject non-`http`/`https` schemes (`ValueError`), lowercase scheme & host, strip `utm_*`, `fbclid`, `gclid`, `mc_cid`, `mc_eid`, `ref`, `amp` query parameters, strip `#fragment`, strip trailing `/` (except root `/`).
  - `article_id_for_url(canonical_url: str) -> str` — `hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:24]`.
  - `parse_published_at(raw: str | None, fallback_utc: datetime) -> datetime` — Transliterate Bangla numerals (`০–৯` → `0–9`), parse Gregorian-in-Bangla month names (standard & common spelling variants like `জানুয়ারি`/`জানুয়ারী`, `ফেব্রুয়ারি`/`ফেব্রুয়ারী`, `আগস্ট`/`আগষ্ট`), parse relative strings (`১ ঘণ্টা আগে`, `৩০ মিনিট আগে`, `2 hours ago`, `আজ`, `গতকাল`), treat naive timestamps as `ZoneInfo("Asia/Dhaka")` (`+06:00`), and return timezone-aware UTC `datetime`.
  - `truncate_snippet(text: str, max_chars: int = 400) -> str` — Normalize text and truncate cleanly at a word boundary without splitting Bangla combining marks.
- `backend/src/bdnews/storage.py`:
  - `NewsStore(db_path: Path)` using `sqlite3` with `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;` and idempotent schema initialization for `articles`, `embeddings`, `cluster_analyses`, and `source_runs`.
  - Methods:
    - `upsert_articles(articles: Sequence[NormalizedArticle]) -> tuple[int, int]` (returns `(total_processed, newly_inserted)`; updates `last_seen_at`, `snippet` if improved, and preserves best/minimum non-null `homepage_rank`).
    - `get_active_articles(window_hours: int, now_utc: datetime) -> list[NormalizedArticle]`
    - `get_missing_embedding_ids(article_ids: Sequence[str], model: str) -> list[str]`
    - `save_embeddings(vectors: dict[str, np.ndarray], model: str) -> None` and `load_embeddings(article_ids: Sequence[str], model: str) -> dict[str, np.ndarray]` (little-endian `float32` blobs).
    - `get_cluster_analysis(model: str, cluster_hash: str) -> ClusterAnalysisItem | None` and `save_cluster_analysis(model: str, cluster_hash: str, item: ClusterAnalysisItem) -> None` (`cache_key = sha256(f"{model}|{cluster_hash}")`).
    - `get_last_http_validators(source_id: str) -> tuple[str | None, str | None]` (`etag`, `last_modified`) and `record_source_run(run_id: str, record: SourceRunRecord) -> None`.
    - `prune_old_data(now_utc: datetime, article_days: int = 7, analysis_days: int = 14, keep_runs: int = 100) -> dict[str, int]`
- `backend/tests/test_normalize.py`
- `backend/tests/test_storage.py`

### Test Cases
- `test_normalize.py`:
  - Bangla conjunct strings containing `ZWJ`/`ZWNJ` survive `normalize_text` unchanged while BOM/U+200B/extra spaces are removed.
  - URL canonicalizer rejects `javascript:alert(1)` / `data:...`, strips `utm_source`/`fbclid`/`#top`, normalizes trailing slashes, and produces stable `24`-char IDs.
  - Date parser converts `"২৫ নভেম্বর ২০২৬, ১৪:৩০"`, `"25 Nov 2026 14:30"` (naive BDT), and `"২ ঘণ্টা আগে"` accurately to UTC.
  - `truncate_snippet` caps at `<= 400` chars on word boundaries.
- `test_storage.py`:
  - Upsert deduplicates by URL, counts new vs existing accurately, and retains the better (`MIN`) `homepage_rank` across refreshes.
  - Embedding float32 round-trip matches original vector within `1e-6`.
  - Cluster analysis cache returns `ClusterAnalysisItem` on hit and isolates distinct model keys (`gemini-4-neon` vs `gemini-4-hydrogen`).
  - `prune_old_data` cascades article deletion to `embeddings`, removes >14d analyses, and retains only latest `keep_runs` batches while preserving HTTP validators.

### Verification Command
```bash
cd backend && uv run pytest tests/test_normalize.py tests/test_storage.py
```

---

## Milestone 3: Resilient 3-Tier Ingestion Engine & Portal Fixtures

### Goal
Build the asynchronous, per-source fault-isolated ingestion pipeline supporting RSS/Atom feeds with conditional HTTP headers, declarative CSS homepage lead extraction (`homepage_rank`), and capped on-demand lead snippet extraction.

### Files to Create
- `backend/src/bdnews/ingest/rss.py` — `parse_feed_bytes(content: bytes, source: SourceConfig, fetched_at: datetime) -> list[NormalizedArticle]` wrapping `feedparser` and handling RSS 2.0, Atom, and malformed XML edge cases.
- `backend/src/bdnews/ingest/homepage.py` — `extract_homepage_leads(html: str, source: SourceConfig, fetched_at: datetime) -> list[NormalizedArticle]` using `BeautifulSoup(html, "lxml")` + `source.homepage_selectors.headline_links`, deduplicating repeated hero links on a homepage while preserving first-seen `homepage_rank = 1..max_leads`.
- `backend/src/bdnews/ingest/snippet.py` — `extract_lead_snippet(html: str, max_chars: int = 400) -> str` running `trafilatura.extract(..., include_comments=False, include_tables=False)` cleanly and truncating via `truncate_snippet`.
- `backend/src/bdnews/ingest/fetcher.py`:
  - `ingest_all_sources(config: AppConfig, store: NewsStore, run_id: str, client: httpx.AsyncClient | None = None) -> list[SourceRunRecord]`.
  - Concurrency: global `asyncio.Semaphore(6)`, per-domain `asyncio.Semaphore(1)` + `0.4s` polite spacing; timeouts `connect=5.0, read=15.0`.
  - Tier 1 (RSS with `ETag` / `If-Modified-Since` and `304` handling) → Tier 2 (Homepage leads merging `homepage_rank` onto RSS items and adding missing front-page articles, acting as full fallback when RSS fails) → Tier 3 (capped to top 10 new/lead items per source lacking a `>= 40`-char summary).
  - Strict `try/except` isolation per source via `asyncio.gather(..., return_exceptions=True)`, mapping HTTP 403/429/Cloudflare signatures to `blocked`, timeouts to `timeout`, empty/bad feeds to `parse_error`, fallback success to `partial`, and skipped sources to `disabled`.
- `backend/tests/fixtures/` — Offline test snapshots:
  - `rss_bangla_sample.xml` (Bangla items with BST timestamps, `ZWJ` ligatures, and tracking params)
  - `rss_english_sample.xml` (English RSS items)
  - `homepage_bangla_sample.html` (Hero `<h1>`/`<h2>`/`<h3>` links for `homepage_rank` extraction)
  - `article_lead_sample.html` (Sample article page for `trafilatura` Tier-3 extraction)
- `backend/tests/test_ingest.py`

### Test Cases (`test_ingest.py`, using `respx` HTTP mocking)
- Parses `rss_bangla_sample.xml` and `rss_english_sample.xml` accurately with normalized dates and stripped tracking params.
- Merges `homepage_rank` from `homepage_bangla_sample.html` onto matching RSS entries and inserts homepage-only hero items.
- Handles `304 Not Modified` without re-parsing RSS while still capturing homepage ranks if enabled.
- Falls back to Tier-2 homepage leads (`status == "partial"`) when RSS returns `403`/`500`.
- Triggers Tier-3 `snippet.py` only for items missing `>= 40`-char summaries (capped at 10).
- Isolates portal timeout/exception (`status == "timeout"` / `"blocked"`) so sibling portals complete `status == "ok"` cleanly.

### Verification Command
```bash
cd backend && uv run pytest tests/test_ingest.py
```

---

## Milestone 4: Cross-Lingual Clustering, Importance Scoring & Blindspot Detection

### Goal
Implement bilingual event clustering (Gemini `gemini-embedding-2` primary + offline TF-IDF/glossary fallback), the 5-signal 0–100 importance ranking model, and deterministic Blindspot detection.

### Files to Create
- `backend/src/bdnews/pipeline/__init__.py`
- `backend/src/bdnews/pipeline/glossary.py` — Curated dictionary of ~90 Bangladesh-specific bilingual entity mappings (institutions, ministries, districts, political/economic bodies, major infrastructure & sports terms, e.g. `বাংলাদেশ ব্যাংক` → `bangladesh_bank`, `নির্বাচন কমিশন` → `election_commission`, `এনবিআর` → `nbr`, `রোহিঙ্গা` → `rohingya`, etc.) plus helper `extract_canonical_tokens(text: str) -> set[str]` (including normalized numbers/currencies/percentages).
- `backend/src/bdnews/pipeline/cluster.py`:
  - `cluster_articles(articles: list[NormalizedArticle], store: NewsStore, config: AppConfig, client: genai.Client | None, no_llm: bool = False) -> tuple[list[Cluster], str | None]` (returns `(clusters, embedding_model_used)`).
  - Primary path:
    - Fetch missing embeddings from `gemini-embedding-2` in batches `<= 100` (`task_type="CLUSTERING"`), L2-normalize, persist to `NewsStore`.
    - Run `AgglomerativeClustering(metric="cosine", linkage="average", distance_threshold=1.0 - config.llm.embedding_similarity_threshold)`.
    - Apply anti-chaining safeguards: split clusters exceeding **48 hours** time span and split members whose average/min intra-cluster cosine similarity drops below `0.68`.
  - Fallback path (`no_llm=True` or no client or embedding error):
    - Separate `bn` and `en` `TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))` + word unigram similarity merging pairs `>= 0.42`.
    - Cross-lingual merge pass using `extract_canonical_tokens` Jaccard overlap `>= 0.55` within a 24-hour publication window, bounded by the same 48-hour max cluster span.
  - Stable deterministic `cluster_id = "c_" + sha256("|".join(sorted(article.id)))[:12]`.
- `backend/src/bdnews/pipeline/rank.py`:
  - `score_cluster(cluster: Cluster, sources_by_id: dict[str, SourceConfig], config: RankingConfig, now_utc: datetime, llm_significance: int | None = None, is_low_value: bool = False) -> tuple[float, ScoreBreakdown]`.
  - Exact sub-score formulas from Spec Section 6.2 (`breadth 35%`, `diversity 20%`, `prominence 20%`, `recency 15%` with 12h half-life + 4pt burst bonus, `impact 10%`), `org_group` deduplication, and `0.55x` `is_low_value` multiplier.
  - `detect_blindspot(cluster: Cluster, sources_by_id: dict[str, SourceConfig]) -> tuple[bool, str | None, str | None, str | None]` returning `(is_blindspot, type, label_en, label_bn)` checking `single_perspective` → `bangla_only` → `english_only` in priority order.
  - `heuristic_topic(cluster: Cluster) -> str` for `--no-llm` mode.
- `backend/tests/test_cluster.py`
- `backend/tests/test_rank.py`

### Test Cases
- `test_cluster.py`:
  - Mocked `gemini-embedding-2` merges a Bangla + English article pair (`cosine >= 0.78`), caches vectors in SQLite (second call makes 0 embedding API calls), and splits pairs separated by `> 48` hours.
  - Anti-chaining validation splits an outlier article pulled into a cluster via bridging.
  - `--no-llm` fallback clusters matching Bangla stories via TF-IDF and links a Bangla + English `Bangladesh Bank` story via `glossary.py` + numeric token overlap.
- `test_rank.py`:
  - Multi-outlet bilingual front-page breaking cluster outranks a single-outlet late-night item and hits exact expected component bounds (`0..35`, `0..20`, `0..20`, `0..15`, `0..10`).
  - `bdnews24_bn` + `bdnews24_en` together contribute **1** `org_group` weight for breadth while still earning the `+8.0` bilingual spread bonus.
  - Burst velocity `+4.0` triggers when `>= 3` distinct `org_group`s publish within a 2h window inside the last 6h.
  - `is_low_value=True` multiplies total score by `0.55`.
  - Blindspot detector flags `single_perspective`, `bangla_only`, and `english_only` accurately with exact EN/BN labels.

### Verification Command
```bash
cd backend && uv run pytest tests/test_cluster.py tests/test_rank.py
```

---

## Milestone 5: Batched Gemini Analysis, Pipeline Runner, CLI & Local FastAPI Server

### Goal
Implement batched Gemini framing synthesis (`gemini-4-neon` → `gemini-4-hydrogen` → `--no-llm`), atomic `digest.json` export, the `bdnews` Typer CLI, and the local single-flight FastAPI server.

### Files to Create
- `backend/src/bdnews/pipeline/analyze.py`:
  - Pydantic batch wrapper (`class BatchAnalysisResponse(BaseModel): items: list[ClusterAnalysisItem]`).
  - `select_clusters_for_analysis(ranked: list[RankedCluster], max_top: int = 25, max_blindspots: int = 5) -> list[RankedCluster]`.
  - Grounded prompt builder enforcing factual snippet-only grounding, specific outlet citations, uniform wire-text detection, and natural Bangladeshi journalistic Bangla.
  - `analyze_clusters(clusters: list[RankedCluster], store: NewsStore, config: AppConfig, client: genai.Client | None, no_llm: bool = False) -> AnalysisResult`:
    - Checks `(primary_model, cluster_hash)` in SQLite first; batches uncached clusters into chunks of `config.llm.batch_size` (6).
    - Implements 3-tier degradation:
      1. `gemini-4-neon` (up to 2 retries with `2s`/`5s` backoff on transient 5xx/network errors; instant switch on `429`/quota errors).
      2. `gemini-4-hydrogen` (`llm_mode = "fallback_model"`), re-checking SQLite cache under the fallback model ID before calling Gemini.
      3. `--no-llm` (`llm_mode = "no_llm"`): reuses any valid cached SQLite analysis or fills `headline_en` / `headline_bn` from highest-weight native source titles, sets `summary_* = None`, `framing_* = []`, and heuristic `topic`.
- `backend/src/bdnews/pipeline/runner.py`:
  - `run_pipeline(config_path: Path, db_path: Path, export_dir: Path, no_llm: bool = False, stage_callback: Callable[[str, str | None], None] | None = None) -> DigestV1`.
  - Orchestrates `ingest` → `cluster` → provisional `rank` & `blindspots` → `analyze` → final re-rank (incorporating Gemini `significance` & `is_low_value`) → `prune_old_data` → atomic write via temporary file + `os.replace()` to `export_dir / "digest.json"` and `export_dir / "archive" / f"{bst_date}.json"`.
- `backend/src/bdnews/server.py`:
  - `create_app(config_path: Path, db_path: Path, export_dir: Path, static_dir: Path, auto_refresh_minutes: int | None = None) -> FastAPI`.
  - Single-flight `asyncio.Lock` guarding background pipeline task; optional lifespan background scheduler when `auto_refresh_minutes` is set.
  - Endpoints: `GET /api/status`, `POST /api/refresh` (`202` or `409`), static mount for `export_dir` at `/data` and `static_dir` at `/` (SPA/static serving).
- `backend/src/bdnews/cli.py`:
  - `bdnews run [--config config/sources.yaml] [--db data/news.db] [--export web/public/data] [--no-llm]`
  - `bdnews serve [--host 127.0.0.1] [--port 8000] [--auto-refresh-minutes 0] [--static-dir web/dist] [--export web/public/data]`
  - `bdnews sources check [--config config/sources.yaml]` (one-shot dry diagnostics table printing RSS + homepage reachability and extracted count per portal).
- `backend/tests/test_analyze.py`
- `backend/tests/test_server.py`
- `backend/tests/test_digest_schema.py`

### Test Cases
- `test_analyze.py`:
  - Cluster-hash cache hit skips Gemini API (`api_calls == 0`).
  - Batch chunking sends `batch_size=6` items per call and validates `ClusterAnalysisItem` outputs.
  - `429 RESOURCE_EXHAUSTED` on `gemini-4-neon` switches cleanly to `gemini-4-hydrogen` (`llm_mode == "fallback_model"`).
  - Double model failure degrades cleanly to `llm_mode == "no_llm"` with native EN/BN headlines and empty framing lists.
- `test_server.py`:
  - `GET /api/status` returns `mode == "local"`, `"idle"`, and `last_run_at`.
  - Concurrent `POST /api/refresh` triggers `202 Accepted` on first call and `409 Conflict` while `asyncio.Lock` is held.
- `test_digest_schema.py`:
  - Runs complete offline pipeline with mocked HTTP fixtures + mocked Gemini client, verifies atomic `digest.json` and `archive/YYYY-MM-DD.json` exist, and validates against `DigestV1.model_validate_json(...)`.

### Verification Command
```bash
cd backend && uv run pytest && uv run ruff check src tests
```

---

## Milestone 6: Svelte 5 + Vite Bilingual Editorial Dashboard (`web/`)

### Goal
Build the fast, accessible, responsive editorial web dashboard in Svelte 5 + TypeScript + Vite that consumes `./data/digest.json` identically on GitHub Pages and on `127.0.0.1:8000`.

### Files to Create
- `web/package.json` — `svelte` v5, `@sveltejs/vite-plugin-svelte`, `vite`, `typescript`, `vitest`, `@testing-library/svelte`, `jsdom`.
- `web/tsconfig.json`
- `web/vite.config.ts` — Set `base: "./"` so all static asset and `./data/digest.json` URLs resolve cleanly under GitHub Pages repository subpaths (`https://<user>.github.io/<repo>/`).
- `web/index.html` — Load `Noto Serif Bengali`, `Hind Siliguri`, `Newsreader`, and `Inter` fonts; set page title `BD News Lens`.
- `web/src/app.css` — Warm editorial light mode (`#faf9f6` bg, `#141413` ink, `#ffffff` cards) & slate dark mode (`#111317` bg, `#f3f4f6` ink, `#1a1d24` cards), `[lang="bn"]` typographic rules (`line-height: 1.65`, slightly bumped sizing for diacritic/matra clarity).
- `web/src/lib/types.ts` — Strict TypeScript interfaces mirroring `DigestV1`.
- `web/src/lib/url.ts` — `safeUrl(raw: string): string | null` allowing only `http:` and `https:` schemes.
- `web/src/lib/api.ts` — `loadDigest()` (`./data/digest.json`), `detectLocalMode()` (`GET ./api/status` with `1500ms` AbortController timeout returning `null` cleanly on 404/non-JSON), `triggerRefresh()`, `pollStatus()`.
- `web/src/lib/filters.ts` — Pure filtering functions (`view: "top" | "blindspots"`, `topic`, `perspective`, bilingual search across `headline_en`, `headline_bn`, `summary_en`, `summary_bn`, and `articles[].title`), plus `resolveDisplayHeadline(story, lang)` handling missing-language fallback in `--no-llm` mode with `[BN]`/`[EN]` indicator.
- `web/src/components/Header.svelte` — Title, BST timestamp (`generated_at_bst`), `EN | বাংলা` pill, Light/Dark theme toggle, clickable Source Health pill (`16/18 synced`), local-only **Refresh Now** button with live pipeline stage banner.
- `web/src/components/FilterBar.svelte` — `Top Stories` / `Blindspots (N)` view tabs, topic chips, dynamic `perspectives_meta` filter, keyword search input, and subtle `fallback_model` / `no_llm` notice banner.
- `web/src/components/PerspectiveBar.svelte` — Ground News–style segmented coverage bar colored via `perspectives_meta` + language/perspective summary pill.
- `web/src/components/SourcesDrawer.svelte` — Collapsible list of original Bangla & English headlines with outlet badge, perspective dot, `Front Page #1` pill when `homepage_rank <= 5`, and `safeUrl()`-validated external links (`target="_blank" rel="noopener noreferrer"`).
- `web/src/components/StoryCard.svelte` & `web/src/components/HeroCard.svelte` — Headline, optional 2-sentence summary, importance score badge with 5-signal breakdown popover, Blindspot badge, framing comparison callout (omitted cleanly when `framing` is empty), and `SourcesDrawer`.
- `web/src/components/HealthModal.svelte` — Modal table listing every portal's sync status, article counts, latency, and error message.
- `web/src/App.svelte` & `web/src/main.ts` — Reactive state orchestration, `localStorage` persistence for `lang` and `theme`, paginated load-more in batches of 25 stories.
- `web/tests/filters.test.ts` & `web/tests/components.test.ts`

### Security & Rendering Rules
- Zero `{@html}` anywhere in Svelte components—all scraped headlines, snippets, and LLM strings render through safe text interpolation.
- Every outbound link passes through `safeUrl()` and falls back to non-clickable text if invalid.

### Test Cases
- `filters.test.ts`: Tests `Top Stories` vs `Blindspots` filtering, perspective filter, Bangla & English keyword matching across underlying source titles, and `resolveDisplayHeadline` in `--no-llm` Bangla-only / English-only clusters.
- `components.test.ts`: Tests `EN | বাংলা` toggle updates rendered headlines/summaries/labels, empty `framing` in `no_llm` mode renders no empty framing section, and `detectLocalMode` hides Refresh controls on 404 while showing them when mocked `/api/status` returns `mode: "local"`.

### Verification Command
```bash
cd web && npm install && npm test && npm run build
```

---

## Milestone 7: GitHub Actions Automation, Live Portal Calibration & End-to-End Verification

### Goal
Wire scheduled GitHub Pages deployment, validate CSS selectors and RSS URLs against live Bangladeshi portals, and verify dual-mode operation end-to-end.

### Files to Create / Refine
- `.github/workflows/update-digest.yml`:
  - Permissions: `contents: read`, `pages: write`, `id-token: write`.
  - Triggers: `schedule: [{ cron: "0 */3 * * *" }]` and `workflow_dispatch`.
  - Steps: Checkout → setup `uv` & Node → restore `data/news.db` via `actions/cache` → `npm --prefix web ci && npm --prefix web run build` → `uv --directory backend run bdnews run --config ../config/sources.yaml --db ../data/news.db --export ../web/dist/data` (using `${{ secrets.GEMINI_API_KEY }}`) → guard check verifying `stories_total > 0` in `web/dist/data/digest.json` before saving cache or deploying (prevents total-network outages from blanking the live Pages site) → save `data/news.db` cache → `actions/upload-pages-artifact` (`path: web/dist`) → `actions/deploy-pages`.
- `README.md` — Concise setup, local usage (`bdnews run`, `bdnews serve`), `sources.yaml` customization, and GitHub Pages secret (`GEMINI_API_KEY`) instructions.
- `config/sources.yaml` — Refine any RSS URLs or `homepage_selectors` discovered during live portal checks.

### End-to-End Verification Sequence
1. **Live Portal Calibration:** Run `cd backend && uv run bdnews sources check --config ../config/sources.yaml` and update any dead RSS URLs or CSS selectors in `config/sources.yaml`.
2. **Offline `--no-llm` Run:** Run `uv run bdnews run --config ../config/sources.yaml --db ../data/news.db --export ../web/public/data --no-llm` and inspect `digest.json` stats (`sources_synced`, `stories_total`, `blindspots_count`).
3. **Full Gemini Run & Cache Hit Check:** With `GEMINI_API_KEY` set, run `uv run bdnews run ...`; verify `llm_mode == "full"` (or `"fallback_model"` if Neon hits limit), inspect EN/BN framing bullets for outlet grounding, then re-run immediately to confirm `cache_hits` rises and `api_calls_made` drops to near zero.
4. **Local Interactive Mode Check:** Run `npm --prefix web run build` then `cd backend && uv run bdnews serve --static-dir ../web/dist --export ../web/dist/data`; open `http://127.0.0.1:8000`, verify `EN | বাংলা` toggle, Blindspots tab, score popover, Health modal, and live **Refresh Now** button.
5. **Static GitHub Pages Simulation Check:** Serve `web/dist/` purely statically via `python3 -m http.server 8080 --directory web/dist` (no `/api/*` endpoints); open `http://127.0.0.1:8080`, confirm the Refresh button auto-hides cleanly and all views/filters work from `digest.json`.

---

## Known Risks & Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Bangladeshi portal Cloudflare challenges or intermittent RSS outages | Missing portal or pipeline crash | Strict per-source `try/except` isolation + Tier-2 homepage extraction fallback + transparent `HealthModal` diagnostics + one-line `enabled: false` toggle in `sources.yaml`. |
| Bangla date & Unicode rendering quirks (`ZWJ`/`ZWNJ` loss, variant month spellings) | Broken Bangla ligatures or misranked dates | Explicit `ZWJ`/`ZWNJ` preservation in `normalize.py`, Bangla numeral/month parser tested against real fixtures, `lang="bn"` + `line-height: 1.65` in CSS. |
| Gemini API rate limits (`429`) or quota exhaustion on cron | Failed updates or stalled UI | Embedding & cluster-hash SQLite caches skip unchanged clusters; `batch_size=6` caps calls; automatic `gemini-4-neon` → `gemini-4-hydrogen` → `--no-llm` degradation chain. |
| GitHub Pages subpath hosting (`/<repo>/`) breaking `/data/digest.json` | 404 blank dashboard on GitHub Pages | Vite `base: "./"` and strictly relative `./data/digest.json` & `./api/status` paths verified via static HTTP server check. |
| Broken network run overwriting healthy live Pages snapshot | Blank public dashboard | Workflow asserts `stories_total > 0` before uploading/deploying Pages artifact, leaving the last healthy deployment untouched on outage. |
