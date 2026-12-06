<script lang="ts">
  import { onDestroy, onMount, tick } from "svelte";
  import { getEditorialSession } from "../../lib/editorialSession";
  import { hasVisitorLocalData } from "../../lib/visitorStore";
  import {
    ANALYTICAL_MODE_META,
    ANALYTICAL_MODE_ORDER,
    AUTHOR_TYPE_META,
    AUTHOR_TYPE_ORDER,
    BCS_PAPER_META,
    BCS_PAPER_ORDER,
    PRIORITY_TIER_META,
    PRIORITY_TIER_ORDER,
    SORT_OPTIONS,
    type AnalyticalMode,
    type AuthorType,
    type BcsPaperFit,
    type BcsThemeMeta,
    type EditorialArticleSummary,
    type EditorialScope,
    type EditorialSort,
    type EditorialsMeta,
    type ListEditorialsParams,
    type PriorityTier,
  } from "../../lib/editorialTypes";
  import ImportEditorialModal from "./ImportEditorialModal.svelte";

  interface Props {
    isAdmin?: boolean;
    isAuthenticated?: boolean;
    onOpenAuth?: (mode: "signin" | "signup") => void;
    onSelectArticle: (articleId: string) => void;
  }

  let {
    isAdmin = true,
    isAuthenticated = true,
    onOpenAuth = () => {},
    onSelectArticle,
  }: Props = $props();

  let visitorHasLocalData = $state(false);

  const PAGE_SIZE = 30;

  let meta: EditorialsMeta | null = $state(null);
  let articles: EditorialArticleSummary[] = $state([]);
  let total = $state(0);
  let loading = $state(true);
  let refreshingList = $state(false);
  let loadingMore = $state(false);
  let error: string | null = $state(null);
  let refreshError: string | null = $state(null);
  let importModalOpen = $state(false);

  const session = getEditorialSession();

  const FILTERS_STORAGE_KEY = "bdnews-editorial-filters";
  const FEED_SCROLL_STORAGE_KEY = "bdnews-editorial-feed-scroll";

  interface SavedEditorialFilters {
    scope: "all" | EditorialScope;
    theme: string;
    sourceId: string;
    statusFilter: "all" | "unread" | "read" | "bookmarked";
    priority: "all" | PriorityTier;
    authorType: "all" | AuthorType;
    analyticalMode: "all" | AnalyticalMode;
    bcsPaper: "all" | BcsPaperFit;
    sort: EditorialSort;
    searchQuery: string;
  }

  function readSavedFilters(): SavedEditorialFilters {
    const defaults: SavedEditorialFilters = {
      scope: "all",
      theme: "all",
      sourceId: "all",
      statusFilter: "all",
      priority: "all",
      authorType: "all",
      analyticalMode: "all",
      bcsPaper: "all",
      sort: "score",
      searchQuery: "",
    };
    try {
      const raw = localStorage.getItem(FILTERS_STORAGE_KEY);
      if (!raw) return defaults;
      const parsed = JSON.parse(raw) as Partial<SavedEditorialFilters>;
      return {
        scope:
          parsed.scope === "bangladesh" || parsed.scope === "international"
            ? parsed.scope
            : "all",
        theme: typeof parsed.theme === "string" && parsed.theme ? parsed.theme : "all",
        sourceId: typeof parsed.sourceId === "string" && parsed.sourceId ? parsed.sourceId : "all",
        statusFilter:
          parsed.statusFilter === "unread" ||
          parsed.statusFilter === "read" ||
          parsed.statusFilter === "bookmarked"
            ? parsed.statusFilter
            : "all",
        priority:
          parsed.priority === "must_read" ||
          parsed.priority === "high_value" ||
          parsed.priority === "worth_reading" ||
          parsed.priority === "skim_later"
            ? parsed.priority
            : "all",
        authorType: typeof parsed.authorType === "string" ? parsed.authorType : "all",
        analyticalMode:
          typeof parsed.analyticalMode === "string" ? parsed.analyticalMode : "all",
        bcsPaper: typeof parsed.bcsPaper === "string" ? parsed.bcsPaper : "all",
        sort:
          parsed.sort === "newest" ||
          parsed.sort === "bd_relevance" ||
          parsed.sort === "global_influence" ||
          parsed.sort === "analytical_depth"
            ? parsed.sort
            : "score",
        searchQuery: typeof parsed.searchQuery === "string" ? parsed.searchQuery : "",
      };
    } catch {
      return defaults;
    }
  }

  function persistFilters() {
    try {
      const payload: SavedEditorialFilters = {
        scope,
        theme,
        sourceId,
        statusFilter,
        priority,
        authorType,
        analyticalMode,
        bcsPaper,
        sort,
        searchQuery,
      };
      localStorage.setItem(FILTERS_STORAGE_KEY, JSON.stringify(payload));
    } catch {
      // Ignore storage errors.
    }
  }

  const initialFilters = readSavedFilters();

  let scope: "all" | EditorialScope = $state(initialFilters.scope);
  let theme = $state(initialFilters.theme);
  let sourceId = $state(initialFilters.sourceId);
  let statusFilter: "all" | "unread" | "read" | "bookmarked" = $state(initialFilters.statusFilter);
  let priority: "all" | PriorityTier = $state(initialFilters.priority);
  let authorType: "all" | AuthorType = $state(initialFilters.authorType);
  let analyticalMode: "all" | AnalyticalMode = $state(initialFilters.analyticalMode);
  let bcsPaper: "all" | BcsPaperFit = $state(initialFilters.bcsPaper);
  let sort: EditorialSort = $state(initialFilters.sort);
  let searchQuery = $state(initialFilters.searchQuery);

  let requestSeq = 0;
  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  let pollTimer: ReturnType<typeof setTimeout> | null = null;
  let feedScrollTimer: ReturnType<typeof setTimeout> | null = null;
  let scrollRestored = false;
  let destroyed = false;

  let themes = $derived<BcsThemeMeta[]>(meta?.themes ?? []);
  let themeMap = $derived(new Map(themes.map((t) => [t.id, t])));
  let enabledSources = $derived(meta?.sources.filter((s) => s.enabled) ?? []);
  let okSourceCount = $derived(
    enabledSources.filter((s) => s.last_status === "ok").length
  );
  let ungradedAiCount = $derived(
    Math.max(0, (meta?.total_articles_count ?? 0) - (meta?.llm_graded_count ?? 0))
  );
  let isBusySyncOrGrade = $derived((meta?.refreshing ?? false) || (meta?.grading ?? false));
  let hasActiveFilters = $derived(
    scope !== "all" ||
      theme !== "all" ||
      sourceId !== "all" ||
      statusFilter !== "all" ||
      priority !== "all" ||
      authorType !== "all" ||
      analyticalMode !== "all" ||
      bcsPaper !== "all" ||
      searchQuery.trim().length > 0
  );
  let hasMore = $derived(articles.length < total);

  function buildParams(offset: number): ListEditorialsParams {
    return {
      scope: scope === "all" ? undefined : scope,
      theme: theme === "all" ? undefined : theme,
      source_id: sourceId === "all" ? undefined : sourceId,
      unread: statusFilter === "unread" ? true : statusFilter === "read" ? false : undefined,
      bookmarked: statusFilter === "bookmarked" ? true : undefined,
      priority: priority === "all" ? undefined : priority,
      author_type: authorType === "all" ? undefined : authorType,
      analytical_mode: analyticalMode === "all" ? undefined : analyticalMode,
      bcs_paper: bcsPaper === "all" ? undefined : bcsPaper,
      sort,
      q: searchQuery.trim() || undefined,
      limit: PAGE_SIZE,
      offset,
    };
  }

  function buildFeedCacheKey(): string {
    return session.buildFeedCacheKey({
      scope,
      theme,
      sourceId,
      statusFilter,
      priority,
      authorType,
      analyticalMode,
      bcsPaper,
      sort,
      q: searchQuery,
    });
  }

  function saveFeedScrollNow() {
    if (typeof window === "undefined") return;
    try {
      sessionStorage.setItem(
        FEED_SCROLL_STORAGE_KEY,
        String(Math.round(window.scrollY || 0))
      );
    } catch {
      // Ignore storage errors.
    }
  }

  function clearSavedFeedScroll() {
    try {
      sessionStorage.removeItem(FEED_SCROLL_STORAGE_KEY);
    } catch {
      // Ignore storage errors.
    }
  }

  async function restoreFeedScrollOnce() {
    if (scrollRestored || destroyed) return;
    scrollRestored = true;
    await tick();
    if (destroyed || typeof window === "undefined" || typeof window.scrollTo !== "function") {
      return;
    }
    try {
      const raw = sessionStorage.getItem(FEED_SCROLL_STORAGE_KEY);
      const y = raw ? Number(raw) : 0;
      window.scrollTo({ top: Number.isFinite(y) && y > 0 ? y : 0 });
    } catch {
      window.scrollTo({ top: 0 });
    }
  }

  function handleSelectArticle(id: string) {
    saveFeedScrollNow();
    onSelectArticle(id);
  }

  async function loadArticles(reset = true) {
    const seq = ++requestSeq;
    const cacheKey = buildFeedCacheKey();

    if (reset) {
      error = null;
      const cached = session.getCachedFeed(cacheKey);
      if (cached) {
        articles = cached.articles;
        total = cached.total;
        loading = false;
        refreshingList = true;
        void restoreFeedScrollOnce();
      } else if (articles.length > 0) {
        refreshingList = true;
      } else {
        loading = true;
      }
    } else {
      loadingMore = true;
    }

    try {
      const offset = reset ? 0 : articles.length;
      const resp = await session.loadFeed(buildParams(offset), cacheKey, {
        appendTo: reset ? undefined : articles,
      });
      if (destroyed || seq !== requestSeq) return;
      total = resp.total;
      articles = resp.articles;
    } catch (err) {
      if (destroyed || seq !== requestSeq) return;
      error = err instanceof Error ? err.message : "Failed to load editorials";
    } finally {
      if (!destroyed && seq === requestSeq) {
        loading = false;
        refreshingList = false;
        loadingMore = false;
        if (reset) {
          void restoreFeedScrollOnce();
        }
      }
    }
  }

  function clearPollTimer() {
    if (pollTimer !== null) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function schedulePoll() {
    clearPollTimer();
    pollTimer = setTimeout(() => {
      void pollMetaOnce();
    }, 1200);
  }

  async function pollMetaOnce() {
    if (destroyed) return;
    try {
      const nextMeta = await session.fetchMeta(true);
      if (destroyed) return;
      meta = nextMeta;
      if (nextMeta.refreshing || nextMeta.grading) {
        schedulePoll();
      } else {
        clearPollTimer();
        if (nextMeta.last_error || nextMeta.last_grade_error) {
          refreshError = nextMeta.last_error || nextMeta.last_grade_error || null;
        }
        session.invalidateFeedCaches();
        await loadArticles(true);
      }
    } catch (err) {
      if (destroyed) return;
      clearPollTimer();
      refreshError = err instanceof Error ? err.message : "Failed to check refresh status";
    }
  }

  async function handleRefresh() {
    refreshError = null;
    try {
      const res = await session.refreshEditorials();
      if (res.started || res.conflict) {
        const nextMeta = await session.fetchMeta(true);
        if (destroyed) return;
        meta = { ...nextMeta, refreshing: true };
        session.setCachedMeta(meta);
        schedulePoll();
      }
    } catch (err) {
      refreshError = err instanceof Error ? err.message : "Failed to refresh editorials";
    }
  }

  async function handleDeepGrade() {
    refreshError = null;
    try {
      const res = await session.triggerGrading();
      if (res.started || res.conflict) {
        const nextMeta = await session.fetchMeta(true);
        if (destroyed) return;
        meta = { ...nextMeta, grading: true };
        session.setCachedMeta(meta);
        schedulePoll();
      }
    } catch (err) {
      refreshError = err instanceof Error ? err.message : "Failed to run AI grading";
    }
  }

  function toggleBookmark(article: EditorialArticleSummary) {
    error = null;
    void session.toggleBookmark(article.id, article).then((res) => {
      if (destroyed) return;
      if (!res.ok && !res.stale) {
        error = res.error ?? "Failed to update bookmark";
      }
    });
  }

  function applyFilterChange() {
    clearSavedFeedScroll();
    persistFilters();
    void loadArticles(true);
  }

  function handleSearchInput(value: string) {
    searchQuery = value;
    persistFilters();
    if (searchTimer !== null) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      void loadArticles(true);
    }, 150);
  }

  function handleSearchSubmit(e: SubmitEvent) {
    e.preventDefault();
    persistFilters();
    if (searchTimer !== null) {
      clearTimeout(searchTimer);
      searchTimer = null;
    }
    void loadArticles(true);
  }

  function resetFilters() {
    clearSavedFeedScroll();
    scope = "all";
    theme = "all";
    sourceId = "all";
    statusFilter = "all";
    priority = "all";
    authorType = "all";
    analyticalMode = "all";
    bcsPaper = "all";
    searchQuery = "";
    persistFilters();
    void loadArticles(true);
  }

  function tierCssClass(tier: PriorityTier): string {
    switch (tier) {
      case "must_read":
        return "tier-must";
      case "high_value":
        return "tier-high";
      case "worth_reading":
        return "tier-worth";
      case "skim_later":
        return "tier-skim";
    }
  }

  function formatDate(iso: string): string {
    const parsed = new Date(iso);
    if (Number.isNaN(parsed.getTime())) return iso;
    return parsed.toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  }

  onMount(() => {
    const existingMeta = session.getCachedMeta();
    if (existingMeta) {
      meta = existingMeta;
    }
    const unsubscribe = session.subscribe(() => {
      if (destroyed) return;
      visitorHasLocalData = !isAuthenticated && hasVisitorLocalData();
      const latestMeta = session.getCachedMeta();
      if (latestMeta) {
        meta = latestMeta;
      }
      const cached = session.getCachedFeed(buildFeedCacheKey());
      if (cached && !loading) {
        articles = cached.articles;
        total = cached.total;
      }
    });
    const onScroll = () => {
      if (!scrollRestored) return;
      if (feedScrollTimer !== null) clearTimeout(feedScrollTimer);
      feedScrollTimer = setTimeout(() => {
        saveFeedScrollNow();
      }, 150);
    };
    window.addEventListener("scroll", onScroll, { passive: true });

    void (async () => {
      visitorHasLocalData = !isAuthenticated && hasVisitorLocalData();
      try {
        const [loadedMeta] = await Promise.all([
          session.fetchMeta(),
          loadArticles(true),
        ]);
        if (destroyed) return;
        meta = loadedMeta;
        if (loadedMeta.refreshing || loadedMeta.grading) {
          schedulePoll();
        }
      } catch (err) {
        if (!destroyed) {
          error = err instanceof Error ? err.message : "Failed to load editorials metadata";
          loading = false;
        }
      }
    })();
    return () => {
      unsubscribe();
      window.removeEventListener("scroll", onScroll);
    };
  });

  onDestroy(() => {
    destroyed = true;
    clearPollTimer();
    if (searchTimer !== null) clearTimeout(searchTimer);
    if (feedScrollTimer !== null) clearTimeout(feedScrollTimer);
  });
</script>

<section class="editorial-desk" aria-label="Editorials">
  <div class="desk-header">
    <div class="desk-heading">
      <h1 class="desk-title">Editorials</h1>
      <p class="desk-sub">
        Bangladesh &amp; international opinion essays for BCS Written &amp; Viva preparation
        {#if !loading}
          · <span>{total} {total === 1 ? "editorial" : "editorials"}</span>
        {/if}
      </p>
    </div>

    <div class="desk-actions">
      {#if isAuthenticated}
        <button
          type="button"
          class="action-btn secondary"
          onclick={() => (importModalOpen = true)}
        >
          + Paste / Import
        </button>
      {/if}
      {#if isAdmin && meta?.llm_grading_available && (ungradedAiCount > 0 || meta?.grading)}
        <button
          type="button"
          class="action-btn secondary"
          disabled={isBusySyncOrGrade}
          onclick={handleDeepGrade}
        >
          {#if meta?.grading}
            <span class="spinner dark" aria-hidden="true"></span>
            <span>Grading with AI...</span>
          {:else}
            <span>Deep Grade with AI ({ungradedAiCount})</span>
          {/if}
        </button>
      {/if}
      {#if isAdmin}
        <button
          type="button"
          class="action-btn primary"
          disabled={isBusySyncOrGrade}
          onclick={handleRefresh}
        >
          {#if meta?.refreshing}
            <span class="spinner" aria-hidden="true"></span>
            <span>Refreshing Editorials...</span>
          {:else}
            <span>Refresh Editorials</span>
          {/if}
        </button>
      {/if}
    </div>
  </div>

  {#if !isAuthenticated && visitorHasLocalData}
    <div class="visitor-sync-strip" role="region" aria-label="Local browser notes notice">
      <span>Saved locally in this browser — sign up to sync your bookmarks &amp; notes across devices.</span>
      <div class="visitor-sync-btns">
        <button type="button" class="action-btn secondary" onclick={() => onOpenAuth("signin")}>
          Sign In
        </button>
        <button type="button" class="action-btn primary" onclick={() => onOpenAuth("signup")}>
          Sign Up to Sync
        </button>
      </div>
    </div>
  {/if}

  {#if isAdmin && meta}
    <details class="source-health-box">
      <summary class="health-summary">
        <span class="health-pill">
          <span class="dot" class:ok={okSourceCount > 0} aria-hidden="true"></span>
          {okSourceCount}/{enabledSources.length} editorial sources synced
        </span>
        {#if meta.last_run_at}
          <span class="last-run">Last sync: {meta.last_run_at}</span>
        {/if}
      </summary>

      <div class="health-table-wrap">
        <table class="health-table">
          <thead>
            <tr>
              <th>Source</th>
              <th>Scope</th>
              <th>Lang</th>
              <th>Status</th>
              <th>Found</th>
              <th>New</th>
              <th>Latency</th>
            </tr>
          </thead>
          <tbody>
            {#each meta.sources as src (src.id)}
              <tr>
                <td>
                  <span class="src-name">{src.name}</span>
                  {#if src.last_error}
                    <div class="src-err">{src.last_error}</div>
                  {/if}
                </td>
                <td>{src.scope === "bangladesh" ? "Bangladesh" : "International"}</td>
                <td>{src.language.toUpperCase()}</td>
                <td>
                  <span class="status-chip status-{src.last_status ?? 'pending'}">
                    {src.last_status ?? (src.enabled ? "not synced" : "disabled")}
                  </span>
                </td>
                <td>{src.last_articles_found}</td>
                <td>{src.last_new_articles}</td>
                <td>{src.last_latency_ms} ms</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </details>
  {/if}

  {#if refreshError}
    <p class="error-banner" role="alert">{refreshError}</p>
  {/if}

  <div class="filters-panel">
    <div class="filter-row">
      <div class="seg-group" role="group" aria-label="Editorial scope">
        <button
          type="button"
          class="seg-btn"
          class:active={scope === "all"}
          aria-pressed={scope === "all"}
          onclick={() => {
            scope = "all";
            applyFilterChange();
          }}
        >
          All
        </button>
        <button
          type="button"
          class="seg-btn"
          class:active={scope === "bangladesh"}
          aria-pressed={scope === "bangladesh"}
          onclick={() => {
            scope = "bangladesh";
            applyFilterChange();
          }}
        >
          Bangladesh
        </button>
        <button
          type="button"
          class="seg-btn"
          class:active={scope === "international"}
          aria-pressed={scope === "international"}
          onclick={() => {
            scope = "international";
            applyFilterChange();
          }}
        >
          International
        </button>
      </div>

      <div class="seg-group" role="group" aria-label="Reading status">
        <button
          type="button"
          class="seg-btn"
          class:active={statusFilter === "all"}
          aria-pressed={statusFilter === "all"}
          onclick={() => {
            statusFilter = "all";
            applyFilterChange();
          }}
        >
          All
        </button>
        <button
          type="button"
          class="seg-btn"
          class:active={statusFilter === "unread"}
          aria-pressed={statusFilter === "unread"}
          onclick={() => {
            statusFilter = "unread";
            applyFilterChange();
          }}
        >
          Unread
        </button>
        <button
          type="button"
          class="seg-btn"
          class:active={statusFilter === "read"}
          aria-pressed={statusFilter === "read"}
          onclick={() => {
            statusFilter = "read";
            applyFilterChange();
          }}
        >
          Read
        </button>
        <button
          type="button"
          class="seg-btn"
          class:active={statusFilter === "bookmarked"}
          aria-pressed={statusFilter === "bookmarked"}
          onclick={() => {
            statusFilter = "bookmarked";
            applyFilterChange();
          }}
        >
          Read Later
        </button>
      </div>

      <div class="select-and-search">
        <label class="sr-only" for="editorial-sort-select">Sort editorials</label>
        <select
          id="editorial-sort-select"
          class="filter-select"
          aria-label="Sort editorials"
          value={sort}
          onchange={(e) => {
            sort = (e.currentTarget as HTMLSelectElement).value as EditorialSort;
            applyFilterChange();
          }}
        >
          {#each SORT_OPTIONS as opt (opt.id)}
            <option value={opt.id}>Sort: {opt.label}</option>
          {/each}
        </select>

        <label class="sr-only" for="editorial-source-filter">Filter by source</label>
        <select
          id="editorial-source-filter"
          class="filter-select"
          value={sourceId}
          onchange={(e) => {
            sourceId = (e.currentTarget as HTMLSelectElement).value;
            applyFilterChange();
          }}
        >
          <option value="all">All sources</option>
          {#if meta}
            {#each meta.sources as src (src.id)}
              <option value={src.id}>{src.name}</option>
            {/each}
          {/if}
        </select>

        <form class="search-form" onsubmit={handleSearchSubmit}>
          <label class="sr-only" for="editorial-search-input">Search editorials</label>
          <input
            id="editorial-search-input"
            type="search"
            class="search-input"
            value={searchQuery}
            placeholder="Search headlines, verdicts, or sources..."
            oninput={(e) => handleSearchInput((e.currentTarget as HTMLInputElement).value)}
          />
        </form>
      </div>
    </div>

    <div class="filter-row triage-row">
      <div class="priority-pills" role="group" aria-label="Filter by Priority Tier">
        <button
          type="button"
          class="theme-pill"
          class:active={priority === "all"}
          aria-pressed={priority === "all"}
          onclick={() => {
            priority = "all";
            applyFilterChange();
          }}
        >
          All Tiers
        </button>
        {#each PRIORITY_TIER_ORDER as tierId (tierId)}
          {@const tier = PRIORITY_TIER_META[tierId]}
          <button
            type="button"
            class="theme-pill {tierCssClass(tierId)}"
            class:active={priority === tierId}
            aria-pressed={priority === tierId}
            title="{tier.description} ({tier.range})"
            onclick={() => {
              priority = tierId;
              applyFilterChange();
            }}
          >
            {tier.label}
          </button>
        {/each}
      </div>

      <div class="triage-selects">
        <select
          class="filter-select"
          aria-label="Filter by Author Type"
          value={authorType}
          onchange={(e) => {
            authorType = (e.currentTarget as HTMLSelectElement).value as "all" | AuthorType;
            applyFilterChange();
          }}
        >
          <option value="all">All authors</option>
          {#each AUTHOR_TYPE_ORDER as aId (aId)}
            <option value={aId}>{AUTHOR_TYPE_META[aId].label}</option>
          {/each}
        </select>

        <select
          class="filter-select"
          aria-label="Filter by Analytical Mode"
          value={analyticalMode}
          onchange={(e) => {
            analyticalMode = (e.currentTarget as HTMLSelectElement).value as
              | "all"
              | AnalyticalMode;
            applyFilterChange();
          }}
        >
          <option value="all">All analytical styles</option>
          {#each ANALYTICAL_MODE_ORDER as mId (mId)}
            <option value={mId}>{ANALYTICAL_MODE_META[mId].label}</option>
          {/each}
        </select>

        <select
          class="filter-select"
          aria-label="Filter by BCS Paper Fit"
          value={bcsPaper}
          onchange={(e) => {
            bcsPaper = (e.currentTarget as HTMLSelectElement).value as "all" | BcsPaperFit;
            applyFilterChange();
          }}
        >
          <option value="all">All BCS papers</option>
          {#each BCS_PAPER_ORDER as pId (pId)}
            <option value={pId}>{BCS_PAPER_META[pId].label}</option>
          {/each}
        </select>
      </div>
    </div>

    {#if themes.length > 0}
      <div class="theme-filter-row" role="group" aria-label="Filter by BCS Essay Theme">
        <button
          type="button"
          class="theme-pill"
          class:active={theme === "all"}
          aria-pressed={theme === "all"}
          onclick={() => {
            theme = "all";
            applyFilterChange();
          }}
        >
          All Themes
        </button>
        {#each themes as item (item.id)}
          <button
            type="button"
            class="theme-pill"
            class:active={theme === item.id}
            aria-pressed={theme === item.id}
            style:--chip-color={item.color}
            title={item.description}
            onclick={() => {
              theme = item.id;
              applyFilterChange();
            }}
          >
            {item.label}
          </button>
        {/each}
      </div>
    {/if}
  </div>

  {#if error}
    <p class="error-banner" role="alert">{error}</p>
  {/if}

  {#if loading && articles.length === 0}
    <div class="state-card">Loading editorials...</div>
  {:else if articles.length === 0}
    <div class="state-card">
      {#if hasActiveFilters}
        <p class="empty-heading">No editorials match the current filters.</p>
        <p class="empty-copy">
          Try clearing filters or broadening your search query.
        </p>
        <button type="button" class="action-btn secondary" onclick={resetFilters}>
          Reset Filters
        </button>
      {:else}
        <p class="empty-heading">No editorials fetched yet.</p>
        {#if isAdmin}
          <p class="empty-copy">
            Click <strong>Refresh Editorials</strong> to scrape all configured Bangladesh and
            international opinion sources, or add one via <strong>+ Paste / Import</strong>.
          </p>
          <button
            type="button"
            class="action-btn primary"
            disabled={meta?.refreshing ?? false}
            onclick={handleRefresh}
          >
            {meta?.refreshing ? "Refreshing Editorials..." : "Refresh Editorials"}
          </button>
        {:else}
          <p class="empty-copy">No shared editorials are available yet. Check back soon.</p>
        {/if}
      {/if}
    </div>
  {:else}
    <div class="cards-list" class:updating={refreshingList}>
      {#each articles as article (article.id)}
        {@const g = article.grade ?? null}
        <article
          class="editorial-card"
          class:is-read={article.is_read}
          onmouseenter={() => session.prefetchArticle(article.id)}
          onfocusin={() => session.prefetchArticle(article.id)}
        >
          <div class="card-meta">
            {#if g}
              <span
                class="priority-badge {tierCssClass(g.priority_tier)}"
                title={PRIORITY_TIER_META[g.priority_tier].description}
              >
                {PRIORITY_TIER_META[g.priority_tier].label} · {g.total_score}/100
                {#if g.grading_source === "llm"}
                  <span class="ai-tag" title="Graded by {g.grading_model ?? 'AI'}">AI</span>
                {/if}
              </span>
            {/if}
            <span class="badge source-badge">{article.source_name}</span>
            <span class="badge scope-badge scope-{article.scope}">
              {article.scope === "bangladesh" ? "Bangladesh" : "International"}
            </span>
            {#if article.is_manual}
              <span class="badge manual-badge">Manual</span>
            {/if}
            {#if article.is_personal}
              <span class="badge personal-badge">Personal</span>
            {/if}
            <span class="meta-text">{formatDate(article.published_at)}</span>
            <span class="meta-text">
              {article.reading_time_min} min · {article.word_count}w
            </span>
            <span class="read-indicator" class:read={article.is_read}>
              {article.is_read ? "Read" : "Unread"}
            </span>
          </div>

          <h2 class="card-title" lang={article.language}>
            <button
              type="button"
              class="title-link-btn"
              onclick={() => handleSelectArticle(article.id)}
            >
              {article.title}
            </button>
          </h2>

          {#if g?.verdict}
            <p class="card-verdict">{g.verdict}</p>
          {/if}

          {#if article.summary}
            <p class="card-summary" lang={article.language}>{article.summary}</p>
          {/if}

          {#if g}
            <div class="card-grading-strip">
              <span class="grade-pill author-pill" title={g.author_bio ?? ""}>
                {AUTHOR_TYPE_META[g.author_type].label}
                {#if article.author}
                  · {article.author}
                {/if}
              </span>
              <span class="grade-pill mode-pill">
                {ANALYTICAL_MODE_META[g.analytical_mode].label}
              </span>
              {#each g.bcs_papers as paperId (paperId)}
                <span class="grade-pill paper-pill">{BCS_PAPER_META[paperId].label}</span>
              {/each}
            </div>

            <details class="marks-breakdown-details">
              <summary class="marks-summary">
                Marks Breakdown: Rel {g.relevance_score}/35 (BD {g.bd_relevance} · Global {g.global_influence}) · Depth {g.analytical_depth_score}/30 · Author {g.author_authority_score}/15 · Craft {g.essay_craft_score}/20
              </summary>
              <div class="marks-detail-grid">
                <div class="mark-item">
                  <span>Bangladesh Relevance</span>
                  <strong>{g.bd_relevance}/100</strong>
                </div>
                <div class="mark-item">
                  <span>Global Influence</span>
                  <strong>{g.global_influence}/100</strong>
                </div>
                <div class="mark-item">
                  <span>Analytical Depth</span>
                  <strong>{g.analytical_depth_score}/30</strong>
                </div>
                <div class="mark-item">
                  <span>Author Authority</span>
                  <strong>{g.author_authority_score}/15</strong>
                </div>
                <div class="mark-item">
                  <span>BCS Essay Craft</span>
                  <strong>{g.essay_craft_score}/20</strong>
                </div>
              </div>
              {#if g.author_bio}
                <p class="author-bio-line">Author background: {g.author_bio}</p>
              {/if}
            </details>
          {/if}

          <div class="card-footer">
            <div class="card-themes">
              {#each article.themes as themeId (themeId)}
                {@const tMeta = themeMap.get(themeId)}
                <span
                  class="card-theme-chip"
                  style:--chip-color={tMeta?.color ?? "var(--brand)"}
                >
                  {tMeta?.label ?? themeId}
                </span>
              {/each}
            </div>

            <div class="card-actions">
              <span class="ann-pill">
                {article.annotation_count}
                {article.annotation_count === 1 ? "note" : "notes"}
              </span>
              <button
                type="button"
                class="bookmark-btn"
                class:bookmarked={article.is_bookmarked}
                aria-pressed={article.is_bookmarked}
                aria-label={article.is_bookmarked ? "Remove from Read Later" : "Save for Read Later"}
                onclick={() => toggleBookmark(article)}
              >
                {article.is_bookmarked ? "★ Saved for Later" : "☆ Read Later"}
              </button>
              <button
                type="button"
                class="read-btn"
                onclick={() => handleSelectArticle(article.id)}
              >
                Open Reader →
              </button>
            </div>
          </div>
        </article>
      {/each}
    </div>

    {#if hasMore}
      <div class="load-more-wrap">
        <button
          type="button"
          class="action-btn secondary"
          disabled={loadingMore}
          onclick={() => loadArticles(false)}
        >
          {loadingMore ? "Loading..." : `Load more (${total - articles.length} remaining)`}
        </button>
      </div>
    {/if}
  {/if}

  <ImportEditorialModal
    open={importModalOpen}
    {themes}
    {isAdmin}
    onClose={() => (importModalOpen = false)}
    onSaved={(saved) => {
      importModalOpen = false;
      onSelectArticle(saved.id);
    }}
  />
</section>

<style>
  .visitor-sync-strip {
    padding: 10px 14px;
    border: 1px solid var(--brand);
    border-radius: 8px;
    background: var(--brand-soft);
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    font-size: 0.86rem;
  }

  .visitor-sync-btns {
    display: flex;
    gap: 8px;
  }

  .personal-badge {
    background: var(--brand-soft);
    color: var(--brand);
    border: 1px solid var(--brand);
  }

  .editorial-desk {
    padding-top: 18px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .desk-header {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-end;
    gap: 12px;
  }

  .desk-title {
    margin: 0;
    font-family: var(--font-serif);
    font-size: 1.5rem;
    line-height: 1.2;
  }

  .desk-sub {
    margin: 4px 0 0;
    color: var(--muted);
    font-size: 0.88rem;
  }

  .desk-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .action-btn {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 7px 14px;
    border-radius: 6px;
    font-size: 0.86rem;
    font-weight: 600;
    cursor: pointer;
  }

  .action-btn.secondary {
    border: 1px solid var(--border);
    background: var(--surface);
  }

  .action-btn.secondary:hover:not(:disabled) {
    border-color: var(--brand);
  }

  .action-btn.primary {
    border: 1px solid var(--brand);
    background: var(--brand);
    color: #ffffff;
  }

  .action-btn:disabled {
    opacity: 0.68;
    cursor: progress;
  }

  .spinner {
    width: 12px;
    height: 12px;
    border: 2px solid rgba(255, 255, 255, 0.4);
    border-top-color: #ffffff;
    border-radius: 999px;
    animation: spin 0.8s linear infinite;
  }

  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  .source-health-box {
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
    padding: 8px 12px;
  }

  .health-summary {
    font-size: 0.84rem;
    color: var(--muted);
    flex-wrap: wrap;
  }

  .health-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-weight: 600;
    color: var(--ink);
  }

  .dot {
    width: 8px;
    height: 8px;
    border-radius: 999px;
    background: var(--amber);
  }

  .dot.ok {
    background: var(--brand);
  }

  .last-run {
    margin-inline-start: 8px;
    font-size: 0.8rem;
  }

  .health-table-wrap {
    margin-top: 10px;
    overflow-x: auto;
  }

  .health-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.82rem;
  }

  .health-table th,
  .health-table td {
    text-align: left;
    padding: 6px 8px;
    border-bottom: 1px solid var(--border);
  }

  .health-table th {
    color: var(--muted);
    font-weight: 600;
  }

  .src-name {
    font-weight: 600;
  }

  .src-err {
    font-size: 0.76rem;
    color: var(--crimson);
  }

  .status-chip {
    display: inline-block;
    padding: 1px 7px;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 600;
    background: var(--surface-muted);
  }

  .status-chip.status-ok {
    background: var(--brand-soft);
    color: var(--brand);
  }

  .status-chip.status-error,
  .status-chip.status-timeout,
  .status-chip.status-blocked {
    background: var(--crimson-soft);
    color: var(--crimson);
  }

  .filters-panel {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px 14px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
  }

  .filter-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
  }

  .seg-group {
    display: inline-flex;
    border: 1px solid var(--border);
    border-radius: 6px;
    overflow: hidden;
    background: var(--surface-muted);
  }

  .seg-btn {
    border: none;
    background: transparent;
    padding: 6px 11px;
    font-size: 0.82rem;
    font-weight: 600;
    color: var(--muted);
    cursor: pointer;
  }

  .seg-btn.active {
    background: var(--surface);
    color: var(--brand);
  }

  .select-and-search {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    flex: 1;
    justify-content: flex-end;
  }

  .filter-select,
  .search-input {
    padding: 6px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    font-size: 0.85rem;
  }

  .search-form {
    flex: 0 1 260px;
    min-width: min(220px, 100%);
  }

  .search-input {
    width: 100%;
  }

  .theme-filter-row {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .theme-pill {
    padding: 4px 11px;
    border: 1px solid var(--border);
    border-radius: 999px;
    background: transparent;
    color: var(--muted);
    font-size: 0.8rem;
    font-weight: 600;
    cursor: pointer;
  }

  .theme-pill.active {
    background: var(--brand-soft);
    border-color: var(--chip-color, var(--brand));
    color: var(--ink);
  }

  .error-banner {
    margin: 0;
    padding: 8px 12px;
    border-radius: 6px;
    background: var(--crimson-soft);
    color: var(--crimson);
    font-size: 0.85rem;
  }

  .state-card {
    padding: 36px 20px;
    border: 1px dashed var(--border);
    border-radius: 10px;
    text-align: center;
    color: var(--muted);
  }

  .empty-heading {
    margin: 0 0 6px;
    font-weight: 600;
    color: var(--ink);
  }

  .empty-copy {
    margin: 0 0 14px;
    font-size: 0.88rem;
  }

  .cards-list {
    display: flex;
    flex-direction: column;
    gap: 12px;
    transition: opacity 120ms ease;
  }

  .cards-list.updating {
    opacity: 0.65;
  }

  .editorial-card {
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--surface);
    padding: 16px 18px;
    display: flex;
    flex-direction: column;
    gap: 9px;
  }

  .editorial-card.is-read {
    opacity: 0.92;
  }

  .card-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    font-size: 0.78rem;
    color: var(--muted);
  }

  .badge {
    padding: 2px 8px;
    border-radius: 999px;
    font-weight: 600;
    font-size: 0.74rem;
    background: var(--surface-muted);
    color: var(--ink);
  }

  .scope-badge.scope-bangladesh {
    background: var(--brand-soft);
    color: var(--brand);
  }

  .scope-badge.scope-international {
    background: var(--amber-soft);
    color: var(--amber);
  }

  .manual-badge {
    border: 1px solid var(--border);
  }

  .read-indicator {
    margin-inline-start: auto;
    font-size: 0.74rem;
    font-weight: 700;
    color: var(--brand);
  }

  .read-indicator.read {
    color: var(--muted);
    font-weight: 500;
  }

  .card-title {
    margin: 0;
    font-family: var(--font-serif);
    font-size: 1.24rem;
    line-height: 1.32;
  }

  .title-link-btn {
    border: none;
    background: transparent;
    padding: 0;
    text-align: left;
    font: inherit;
    color: inherit;
    cursor: pointer;
  }

  .title-link-btn:hover {
    color: var(--brand);
  }

  .card-summary {
    margin: 0;
    color: var(--muted);
    font-size: 0.92rem;
    line-height: 1.5;
  }

  .spinner.dark {
    border-color: rgba(11, 107, 79, 0.25);
    border-top-color: var(--brand);
  }

  .triage-row {
    justify-content: space-between;
    padding-top: 6px;
    border-top: 1px dashed var(--border);
  }

  .priority-pills,
  .triage-selects {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }

  .priority-badge {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 700;
    border: 1px solid transparent;
  }

  .tier-must {
    background: var(--tier-must-bg);
    color: var(--tier-must-fg);
    border-color: var(--tier-must-border);
  }

  .tier-high {
    background: var(--tier-high-bg);
    color: var(--tier-high-fg);
    border-color: var(--tier-high-border);
  }

  .tier-worth {
    background: var(--tier-worth-bg);
    color: var(--tier-worth-fg);
    border-color: var(--tier-worth-border);
  }

  .tier-skim {
    background: var(--tier-skim-bg);
    color: var(--tier-skim-fg);
    border-color: var(--tier-skim-border);
  }

  .theme-pill.tier-must,
  .theme-pill.tier-high,
  .theme-pill.tier-worth,
  .theme-pill.tier-skim {
    opacity: 0.85;
  }

  .theme-pill.tier-must.active,
  .theme-pill.tier-high.active,
  .theme-pill.tier-worth.active,
  .theme-pill.tier-skim.active {
    opacity: 1;
    box-shadow: 0 0 0 1px currentColor;
  }

  .ai-tag {
    padding: 0 5px;
    border-radius: 4px;
    font-size: 0.66rem;
    letter-spacing: 0.03em;
    background: rgba(0, 0, 0, 0.1);
  }

  .card-verdict {
    margin: 0;
    font-size: 0.87rem;
    font-weight: 500;
    color: var(--ink);
  }

  .card-grading-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .grade-pill {
    padding: 2px 8px;
    border-radius: 6px;
    font-size: 0.74rem;
    font-weight: 600;
    background: var(--surface-muted);
    color: var(--ink);
  }

  .grade-pill.paper-pill {
    background: var(--bg);
    border: 1px solid var(--border);
    color: var(--muted);
  }

  .marks-breakdown-details {
    font-size: 0.8rem;
    color: var(--muted);
  }

  .marks-summary {
    font-size: 0.78rem;
    font-weight: 600;
    color: var(--muted);
  }

  .marks-detail-grid {
    margin-top: 8px;
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 8px;
    padding: 8px 10px;
    border-radius: 6px;
    background: var(--bg);
    border: 1px solid var(--border);
  }

  .mark-item {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    font-size: 0.78rem;
  }

  .mark-item strong {
    color: var(--ink);
  }

  .author-bio-line {
    margin: 6px 0 0;
    font-size: 0.78rem;
    font-style: italic;
  }

  .card-footer {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    padding-top: 6px;
    border-top: 1px solid var(--border);
  }

  .card-themes {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .card-theme-chip {
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 600;
    background: var(--bg);
    border: 1px solid var(--border);
    border-inline-start: 3px solid var(--chip-color, var(--brand));
  }

  .card-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-inline-start: auto;
  }

  .ann-pill {
    font-size: 0.76rem;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 999px;
    background: var(--surface-muted);
    color: var(--muted);
  }

  .bookmark-btn,
  .read-btn {
    padding: 4px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    font-size: 0.8rem;
    font-weight: 600;
    cursor: pointer;
  }

  .bookmark-btn.bookmarked {
    background: var(--amber-soft);
    border-color: var(--amber);
    color: var(--amber);
  }

  .read-btn {
    background: var(--brand-soft);
    border-color: var(--brand);
    color: var(--brand);
  }

  .load-more-wrap {
    display: flex;
    justify-content: center;
    padding-top: 6px;
  }

  .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    padding: 0;
    margin: -1px;
    overflow: hidden;
    clip: rect(0, 0, 0, 0);
    border: 0;
  }
</style>
