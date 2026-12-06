<script lang="ts">
  import { onMount } from "svelte";
  import AdminUsersModal from "./components/AdminUsersModal.svelte";
  import AuthModal from "./components/AuthModal.svelte";
  import BrandLogo from "./components/BrandLogo.svelte";
  import EditorialFeed from "./components/editorials/EditorialFeed.svelte";
  import EditorialReader from "./components/editorials/EditorialReader.svelte";
  import EssayNotebook from "./components/editorials/EssayNotebook.svelte";
  import FilterBar from "./components/FilterBar.svelte";
  import Header from "./components/Header.svelte";
  import HealthModal from "./components/HealthModal.svelte";
  import HeroCard from "./components/HeroCard.svelte";
  import ProfileModal from "./components/ProfileModal.svelte";
  import StoryCard from "./components/StoryCard.svelte";
  import { detectLocalMode, loadDigest, triggerRefresh } from "./lib/api";
  import {
    clearSyncNotice,
    getAuthState,
    initAuth,
    signOut,
    subscribeAuth,
    syncVisitorLocalDataToServer,
  } from "./lib/auth";
  import type { AuthState, WorkspaceTab } from "./lib/editorialTypes";
  import { filterStories } from "./lib/filters";
  import { getEffectiveScheme, initThemeSync, toggleColorScheme } from "./lib/theme";
  import type { DigestStats, DigestV1, LocalStatus, UILang } from "./lib/types";
  import { hasVisitorLocalData } from "./lib/visitorStore";

  const PAGE_SIZE = 25;

  const FALLBACK_STATS: DigestStats = {
    sources_total: 0,
    sources_synced: 0,
    articles_in_window: 0,
    stories_total: 0,
    stories_analyzed: 0,
    blindspots_count: 0,
    api_calls_made: 0,
    cache_hits: 0,
  };

  function readSavedLang(): UILang {
    try {
      return localStorage.getItem("bdnews-lang") === "bn" ? "bn" : "en";
    } catch {
      return "en";
    }
  }

  const UI_STATE_KEY = "bdnews-ui-state";

  interface NavState {
    workspace: WorkspaceTab;
    selectedEditorialId: string | null;
  }

  function parseHashNav(hash: string): NavState | null {
    const clean = hash.replace(/^#\/?/, "").trim();
    if (!clean) return null;
    if (clean === "news") {
      return { workspace: "news", selectedEditorialId: null };
    }
    if (clean === "notebook") {
      return { workspace: "notebook", selectedEditorialId: null };
    }
    if (clean === "editorials") {
      return { workspace: "editorials", selectedEditorialId: null };
    }
    if (clean.startsWith("editorials/")) {
      const id = decodeURIComponent(clean.slice("editorials/".length)).trim();
      return { workspace: "editorials", selectedEditorialId: id || null };
    }
    return null;
  }

  function readInitialNavState(): NavState {
    if (typeof window !== "undefined") {
      const fromHash = parseHashNav(window.location.hash);
      if (fromHash) return fromHash;
    }
    try {
      const raw = localStorage.getItem(UI_STATE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<NavState>;
        if (
          parsed.workspace === "news" ||
          parsed.workspace === "editorials" ||
          parsed.workspace === "notebook"
        ) {
          return {
            workspace: parsed.workspace,
            selectedEditorialId:
              parsed.workspace === "editorials" && typeof parsed.selectedEditorialId === "string"
                ? parsed.selectedEditorialId
                : null,
          };
        }
      }
    } catch {
      // Ignore storage errors.
    }
    return { workspace: "news", selectedEditorialId: null };
  }

  function persistNavState(nextWorkspace: WorkspaceTab, nextArticleId: string | null) {
    try {
      localStorage.setItem(
        UI_STATE_KEY,
        JSON.stringify({ workspace: nextWorkspace, selectedEditorialId: nextArticleId })
      );
    } catch {
      // Ignore storage errors.
    }
    if (typeof window !== "undefined") {
      const nextHash =
        nextWorkspace === "editorials"
          ? nextArticleId
            ? `#editorials/${encodeURIComponent(nextArticleId)}`
            : "#editorials"
          : nextWorkspace === "notebook"
            ? "#notebook"
            : "#news";
      if (window.location.hash !== nextHash) {
        window.history.replaceState(null, "", nextHash);
      }
    }
  }

  const initialNav = readInitialNavState();

  let lang: UILang = $state(readSavedLang());
  let scheme: "light" | "dark" = $state(getEffectiveScheme());
  let digest: DigestV1 | null = $state(null);
  let loadError: string | null = $state(null);
  let localStatus: LocalStatus | null = $state(null);
  let localChecked: boolean = $state(false);
  let refreshError: string | null = $state(null);

  let workspace: WorkspaceTab = $state(initialNav.workspace);
  let selectedEditorialId: string | null = $state(initialNav.selectedEditorialId);
  let focusAnnotationId: string | null = $state(null);

  let view: "top" | "blindspots" = $state("top");
  let topic = $state("All");
  let perspective = $state("all");
  let query = $state("");
  let visibleCount = $state(PAGE_SIZE);
  let healthOpen = $state(false);
  let authState: AuthState = $state(getAuthState());
  let authModalOpen = $state(false);
  let authModalMode: "signin" | "signup" | "reset" = $state("signin");
  let profileOpen = $state(false);
  let adminUsersOpen = $state(false);

  function openAuthModal(mode: "signin" | "signup" | "reset" = "signin") {
    authModalMode = mode;
    authModalOpen = true;
  }

  let isReaderWide = $derived(
    workspace === "editorials" && selectedEditorialId !== null && localStatus !== null
  );

  let filteredStories = $derived(
    digest ? filterStories(digest.stories, { view, topic, perspective, query }) : []
  );
  let shownStories = $derived(filteredStories.slice(0, visibleCount));
  let leadStory = $derived(view === "top" && shownStories.length > 0 ? shownStories[0] : null);
  let streamStories = $derived(leadStory ? shownStories.slice(1) : shownStories);
  let hasMore = $derived(filteredStories.length > visibleCount);

  function handleToggleLang() {
    lang = lang === "en" ? "bn" : "en";
    try {
      localStorage.setItem("bdnews-lang", lang);
    } catch {
      // Ignore storage errors.
    }
  }

  function handleToggleTheme() {
    scheme = toggleColorScheme();
  }

  async function pollUntilIdle() {
    while (true) {
      await new Promise((r) => setTimeout(r, 1500));
      const status = await detectLocalMode();
      if (!status) break;
      localStatus = status;
      if (!status.refreshing) {
        if (status.last_error) {
          refreshError = status.last_error;
        }
        try {
          digest = await loadDigest(true);
        } catch (err) {
          refreshError = err instanceof Error ? err.message : String(err);
        }
        break;
      }
    }
  }

  async function handleRefresh() {
    refreshError = null;
    try {
      const res = await triggerRefresh(false);
      if (res.conflict || res.started) {
        const status = await detectLocalMode();
        if (status) localStatus = status;
        await pollUntilIdle();
      }
    } catch (err) {
      refreshError = err instanceof Error ? err.message : String(err);
    }
  }

  function handleWorkspaceChange(tab: WorkspaceTab) {
    workspace = tab;
    selectedEditorialId = null;
    focusAnnotationId = null;
    persistNavState(workspace, selectedEditorialId);
  }

  function handleOpenEditorial(articleId: string, annotationId: string | null = null) {
    workspace = "editorials";
    selectedEditorialId = articleId;
    focusAnnotationId = annotationId;
    persistNavState(workspace, selectedEditorialId);
  }

  onMount(() => {
    const cleanupTheme = initThemeSync((nextScheme) => {
      scheme = nextScheme;
    });
    const unsubAuth = subscribeAuth((nextAuth) => {
      authState = nextAuth;
    });
    void initAuth();

    const onHashChange = () => {
      const fromHash = parseHashNav(window.location.hash);
      if (!fromHash) return;
      workspace = fromHash.workspace;
      selectedEditorialId = fromHash.selectedEditorialId;
      focusAnnotationId = null;
      try {
        localStorage.setItem(
          UI_STATE_KEY,
          JSON.stringify({ workspace, selectedEditorialId })
        );
      } catch {
        // Ignore storage errors.
      }
    };
    window.addEventListener("hashchange", onHashChange);

    void loadDigest()
      .then((loaded) => {
        digest = loaded;
      })
      .catch((err) => {
        loadError = err instanceof Error ? err.message : String(err);
      });

    void detectLocalMode()
      .then((detectedStatus) => {
        localStatus = detectedStatus;
        localChecked = true;
        if (detectedStatus?.refreshing) {
          void pollUntilIdle();
        }
      })
      .catch(() => {
        localStatus = null;
        localChecked = true;
      });

    return () => {
      cleanupTheme();
      unsubAuth();
      window.removeEventListener("hashchange", onHashChange);
    };
  });
</script>

<div class="page-shell" class:wide={isReaderWide}>
  {#if digest || localStatus !== null}
    <Header
      {lang}
      {scheme}
      generatedAt={digest ? digest.generated_at : null}
      generatedAtBst={digest ? digest.generated_at_bst : "—"}
      stats={digest ? digest.stats : FALLBACK_STATS}
      {localStatus}
      {refreshError}
      {workspace}
      {authState}
      onWorkspaceChange={handleWorkspaceChange}
      onToggleLang={handleToggleLang}
      onToggleTheme={handleToggleTheme}
      onOpenHealth={() => (healthOpen = true)}
      onRefresh={handleRefresh}
      onOpenAuth={(mode) => openAuthModal(mode)}
      onOpenProfile={() => (profileOpen = true)}
      onOpenAdminUsers={() => (adminUsersOpen = true)}
      onSignOut={() => void signOut()}
    />

    {#if authState.syncNotice}
      <div class="sync-notice-banner" role="status">
        <span>{authState.syncNotice}</span>
        <div class="sync-notice-actions">
          {#if authState.isAuthenticated && hasVisitorLocalData()}
            <button
              type="button"
              class="sync-retry-btn"
              onclick={() => void syncVisitorLocalDataToServer()}
            >
              Retry Sync
            </button>
          {/if}
          <button type="button" class="sync-dismiss-btn" onclick={clearSyncNotice}>
            Dismiss
          </button>
        </div>
      </div>
    {/if}

    {#if workspace === "news"}
      {#if digest}
        <FilterBar
          {lang}
          {view}
          {topic}
          {perspective}
          {query}
          blindspotsCount={digest.stats.blindspots_count}
          perspectivesMeta={digest.perspectives_meta}
          llmMode={digest.llm_mode}
          analysisModel={digest.models_used.analysis}
          onViewChange={(v) => {
            view = v;
            visibleCount = PAGE_SIZE;
          }}
          onTopicChange={(t) => {
            topic = t;
            visibleCount = PAGE_SIZE;
          }}
          onPerspectiveChange={(p) => {
            perspective = p;
            visibleCount = PAGE_SIZE;
          }}
          onQueryChange={(q) => {
            query = q;
            visibleCount = PAGE_SIZE;
          }}
        />

        <main class="story-feed">
          {#if shownStories.length === 0}
            <p class="empty-state" lang={lang}>
              {lang === "bn"
                ? "নির্বাচিত ফিল্টারে কোনো সংবাদ পাওয়া যায়নি।"
                : "No stories match the current filters."}
            </p>
          {:else}
            {#if leadStory}
              <HeroCard story={leadStory} perspectivesMeta={digest.perspectives_meta} {lang} />
            {/if}

            {#each streamStories as story (story.cluster_id)}
              <StoryCard {story} perspectivesMeta={digest.perspectives_meta} {lang} />
            {/each}

            {#if hasMore}
              <div class="load-more-wrap">
                <button
                  type="button"
                  class="load-more-btn"
                  onclick={() => (visibleCount += PAGE_SIZE)}
                  lang={lang}
                >
                  {lang === "bn"
                    ? `আরও সংবাদ দেখুন (${filteredStories.length - visibleCount}টি বাকি)`
                    : `Show more stories (${filteredStories.length - visibleCount} remaining)`}
                </button>
              </div>
            {/if}
          {/if}
        </main>

        {#if authState.isAdmin}
          <HealthModal
            open={healthOpen}
            sourceHealth={digest.source_health}
            perspectivesMeta={digest.perspectives_meta}
            {lang}
            onClose={() => (healthOpen = false)}
          />
        {/if}
      {:else if loadError}
        <main class="state-box" role="alert">
          <div class="state-logo"><BrandLogo size={48} /></div>
          <h1>BD News Lens</h1>
          <p>{loadError}</p>
        </main>
      {:else}
        <main class="state-box">
          <div class="state-logo"><BrandLogo size={48} /></div>
          <h1>BD News Lens</h1>
          <p>Loading latest Bangladesh headlines...</p>
        </main>
      {/if}
    {:else if !localChecked}
      <main class="state-box">
        <p>Restoring workspace...</p>
      </main>
    {:else if localStatus === null}
      <main class="static-fallback-card" role="region" aria-label="Local mode required">
        <h2>
          {workspace === "editorials" ? "Editorials" : "Essay Notebook"} requires local mode
        </h2>
        <p>
          Scraping editorials, importing custom opinion pieces, and saving highlights or vocabulary
          notes to SQLite requires running <code>bdnews serve</code> locally.
        </p>
      </main>
    {:else if workspace === "editorials"}
      {#key `${authState.user?.user_id ?? "visitor"}:${authState.syncRevision}`}
        {#if selectedEditorialId}
          <EditorialReader
            articleId={selectedEditorialId}
            {focusAnnotationId}
            isAdmin={authState.isAdmin}
            isAuthenticated={authState.isAuthenticated}
            onOpenAuth={(mode) => openAuthModal(mode)}
            onBack={() => {
              selectedEditorialId = null;
              focusAnnotationId = null;
              persistNavState("editorials", null);
            }}
            onDeleted={() => {
              selectedEditorialId = null;
              focusAnnotationId = null;
              persistNavState("editorials", null);
            }}
          />
        {:else}
          <EditorialFeed
            isAdmin={authState.isAdmin}
            isAuthenticated={authState.isAuthenticated}
            onOpenAuth={(mode) => openAuthModal(mode)}
            onSelectArticle={(id) => handleOpenEditorial(id, null)}
          />
        {/if}
      {/key}
    {:else}
      {#key `${authState.user?.user_id ?? "visitor"}:${authState.syncRevision}`}
        <EssayNotebook
          isAuthenticated={authState.isAuthenticated}
          onOpenAuth={(mode) => openAuthModal(mode)}
          onOpenArticle={(articleId, annotationId) => handleOpenEditorial(articleId, annotationId)}
        />
      {/key}
    {/if}
  {:else if loadError}
    <main class="state-box" role="alert">
      <div class="state-logo"><BrandLogo size={48} /></div>
      <h1>BD News Lens</h1>
      <p>{loadError}</p>
    </main>
  {:else}
    <main class="state-box">
      <div class="state-logo"><BrandLogo size={48} /></div>
      <h1>BD News Lens</h1>
      <p>Loading latest Bangladesh headlines...</p>
    </main>
  {/if}

  <AuthModal
    open={authModalOpen}
    initialMode={authModalMode}
    onClose={() => (authModalOpen = false)}
  />

  <ProfileModal
    open={profileOpen}
    user={authState.user}
    authMode={authState.authMode}
    onClose={() => (profileOpen = false)}
  />

  {#if authState.isAdmin}
    <AdminUsersModal
      open={adminUsersOpen}
      currentUserId={authState.user?.user_id ?? null}
      onClose={() => (adminUsersOpen = false)}
    />
  {/if}
</div>

<style>
  .story-feed {
    padding-top: 18px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .empty-state,
  .state-box {
    padding: 40px 20px;
    text-align: center;
    color: var(--muted);
  }

  .state-logo {
    display: flex;
    justify-content: center;
    margin-bottom: 12px;
  }

  .static-fallback-card {
    margin: 28px auto;
    max-width: 640px;
    padding: 24px 28px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--surface);
  }

  .static-fallback-card h2 {
    margin: 0 0 10px;
    font-family: var(--font-serif);
    font-size: 1.3rem;
  }

  .static-fallback-card p {
    margin: 0 0 8px;
    color: var(--muted);
    line-height: 1.55;
  }

  .static-fallback-card code {
    padding: 2px 6px;
    border-radius: 4px;
    background: var(--surface-muted);
    color: var(--ink);
    font-size: 0.9em;
  }

  .load-more-wrap {
    display: flex;
    justify-content: center;
    padding-top: 8px;
  }

  .load-more-btn {
    padding: 9px 18px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    font-weight: 600;
    cursor: pointer;
  }

  .load-more-btn:hover {
    border-color: var(--brand);
    color: var(--brand);
  }

  .sync-notice-banner {
    margin-top: 12px;
    padding: 9px 14px;
    border: 1px solid var(--brand);
    border-radius: 8px;
    background: var(--brand-soft);
    color: var(--ink);
    font-size: 0.86rem;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }

  .sync-notice-actions {
    display: flex;
    gap: 8px;
  }

  .sync-retry-btn,
  .sync-dismiss-btn {
    padding: 4px 10px;
    border-radius: 5px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink);
    font-size: 0.8rem;
    cursor: pointer;
  }
</style>
