<script lang="ts">
  import { onMount } from "svelte";
  import FilterBar from "./components/FilterBar.svelte";
  import Header from "./components/Header.svelte";
  import HealthModal from "./components/HealthModal.svelte";
  import HeroCard from "./components/HeroCard.svelte";
  import StoryCard from "./components/StoryCard.svelte";
  import { detectLocalMode, loadDigest, triggerRefresh } from "./lib/api";
  import { filterStories } from "./lib/filters";
  import { getEffectiveScheme, initThemeSync, toggleColorScheme } from "./lib/theme";
  import type { DigestV1, LocalStatus, UILang } from "./lib/types";

  const PAGE_SIZE = 25;

  function readSavedLang(): UILang {
    try {
      return localStorage.getItem("bdnews-lang") === "bn" ? "bn" : "en";
    } catch {
      return "en";
    }
  }

  let lang: UILang = $state(readSavedLang());
  let scheme: "light" | "dark" = $state(getEffectiveScheme());
  let digest: DigestV1 | null = $state(null);
  let loadError: string | null = $state(null);
  let localStatus: LocalStatus | null = $state(null);
  let refreshError: string | null = $state(null);

  let view: "top" | "blindspots" = $state("top");
  let topic = $state("All");
  let perspective = $state("all");
  let query = $state("");
  let visibleCount = $state(PAGE_SIZE);
  let healthOpen = $state(false);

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

  onMount(() => {
    const cleanupTheme = initThemeSync((nextScheme) => {
      scheme = nextScheme;
    });

    void (async () => {
      try {
        const [loadedDigest, detectedStatus] = await Promise.all([
          loadDigest(),
          detectLocalMode(),
        ]);
        digest = loadedDigest;
        localStatus = detectedStatus;
        if (detectedStatus?.refreshing) {
          void pollUntilIdle();
        }
      } catch (err) {
        loadError = err instanceof Error ? err.message : String(err);
      }
    })();

    return cleanupTheme;
  });
</script>

<div class="page-shell">
  {#if digest}
    <Header
      {lang}
      {scheme}
      generatedAtBst={digest.generated_at_bst}
      stats={digest.stats}
      {localStatus}
      {refreshError}
      onToggleLang={handleToggleLang}
      onToggleTheme={handleToggleTheme}
      onOpenHealth={() => (healthOpen = true)}
      onRefresh={handleRefresh}
    />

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

    <HealthModal
      open={healthOpen}
      sourceHealth={digest.source_health}
      perspectivesMeta={digest.perspectives_meta}
      {lang}
      onClose={() => (healthOpen = false)}
    />
  {:else if loadError}
    <main class="state-box" role="alert">
      <h1>BD News Lens</h1>
      <p>{loadError}</p>
    </main>
  {:else}
    <main class="state-box">
      <h1>BD News Lens</h1>
      <p>Loading latest Bangladesh headlines...</p>
    </main>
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
</style>
