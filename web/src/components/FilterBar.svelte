<script lang="ts">
  import { topicLabel } from "../lib/filters";
  import type { LLMMode, PerspectiveMeta, UILang } from "../lib/types";

  interface Props {
    lang: UILang;
    view: "top" | "blindspots";
    topic: string;
    perspective: string;
    query: string;
    blindspotsCount: number;
    perspectivesMeta: Record<string, PerspectiveMeta>;
    llmMode: LLMMode;
    analysisModel: string | null;
    onViewChange: (view: "top" | "blindspots") => void;
    onTopicChange: (topic: string) => void;
    onPerspectiveChange: (perspective: string) => void;
    onQueryChange: (query: string) => void;
  }

  let {
    lang,
    view,
    topic,
    perspective,
    query,
    blindspotsCount,
    perspectivesMeta,
    llmMode,
    analysisModel,
    onViewChange,
    onTopicChange,
    onPerspectiveChange,
    onQueryChange,
  }: Props = $props();

  const TOPICS = [
    "All",
    "Politics",
    "Governance",
    "Economy",
    "Foreign Affairs",
    "Law & Order",
    "Society",
    "Tech & Education",
    "Sports",
    "Other",
  ];
</script>

<section class="filter-bar" aria-label={lang === "bn" ? "সংবাদ ফিল্টার" : "Story filters"}>
  <div class="nav-row">
    <div class="view-tabs" role="tablist" aria-label="Story views">
      <button
        type="button"
        role="tab"
        aria-selected={view === "top"}
        class="tab-btn"
        class:active={view === "top"}
        onclick={() => onViewChange("top")}
      >
        <span lang={lang}>{lang === "bn" ? "শীর্ষ সংবাদ" : "Top Stories"}</span>
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={view === "blindspots"}
        class="tab-btn"
        class:active={view === "blindspots"}
        onclick={() => onViewChange("blindspots")}
      >
        <span lang={lang}>{lang === "bn" ? "ব্লাইন্ডস্পট" : "Blindspots"}</span>
        <span class="count-badge">{blindspotsCount}</span>
      </button>
    </div>

    <div class="search-and-persp">
      <label class="sr-only" for="persp-select">
        {lang === "bn" ? "দৃষ্টিভঙ্গি নির্বাচন" : "Filter by perspective"}
      </label>
      <select
        id="persp-select"
        class="select-input"
        value={perspective}
        onchange={(e) => onPerspectiveChange((e.currentTarget as HTMLSelectElement).value)}
      >
        <option value="all">
          {lang === "bn" ? "সব দৃষ্টিভঙ্গি" : "All perspectives"}
        </option>
        {#each Object.entries(perspectivesMeta) as [key, meta] (key)}
          <option value={key}>{lang === "bn" ? meta.label_bn : meta.label_en}</option>
        {/each}
      </select>

      <label class="sr-only" for="story-search">
        {lang === "bn" ? "শিরোনাম খুঁজুন" : "Search stories"}
      </label>
      <input
        id="story-search"
        type="search"
        class="search-input"
        value={query}
        placeholder={lang === "bn" ? "শিরোনাম বা বিষয় খুঁজুন..." : "Search headlines or outlets..."}
        oninput={(e) => onQueryChange((e.currentTarget as HTMLInputElement).value)}
      />
    </div>
  </div>

  <div class="topic-row">
    {#each TOPICS as t (t)}
      <button
        type="button"
        class="topic-pill"
        class:active={topic === t}
        onclick={() => onTopicChange(t)}
      >
        <span lang={lang}>{topicLabel(t, lang)}</span>
      </button>
    {/each}
  </div>

  {#if llmMode === "fallback_model"}
    <p class="mode-banner fallback" lang={lang}>
      {lang === "bn"
        ? `বিকল্প মডেল (${analysisModel ?? "gemini-4-hydrogen"}) ব্যবহার করে বিশ্লেষণ সম্পন্ন হয়েছে।`
        : `Analyzed using fallback model (${analysisModel ?? "gemini-4-hydrogen"}).`}
    </p>
  {:else if llmMode === "no_llm"}
    <p class="mode-banner nollm" lang={lang}>
      {lang === "bn"
        ? "নন-এলএলএম মোড — এআই সারসংক্ষেপ ছাড়া বহু-মাধ্যমের গুচ্ছ ও মূল শিরোনাম দেখানো হচ্ছে।"
        : "Non-LLM mode — showing multi-source clusters and native headlines without AI summaries."}
    </p>
  {/if}
</section>

<style>
  .filter-bar {
    padding: 14px 0;
    border-bottom: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  .nav-row {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
  }

  .view-tabs {
    display: inline-flex;
    gap: 6px;
  }

  .tab-btn {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 7px 14px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    cursor: pointer;
    font-weight: 600;
    font-size: 0.9rem;
  }

  .tab-btn.active {
    background: var(--brand-soft);
    border-color: var(--brand);
    color: var(--brand);
  }

  .count-badge {
    font-size: 0.78rem;
    padding: 1px 6px;
    border-radius: 999px;
    background: var(--crimson-soft);
    color: var(--crimson);
  }

  .search-and-persp {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    flex: 1;
    justify-content: flex-end;
  }

  .select-input,
  .search-input {
    padding: 7px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    font-size: 0.88rem;
  }

  .search-input {
    min-width: min(260px, 100%);
    flex: 0 1 280px;
  }

  .topic-row {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .topic-pill {
    padding: 4px 11px;
    border: 1px solid var(--border);
    border-radius: 999px;
    background: transparent;
    color: var(--muted);
    cursor: pointer;
    font-size: 0.82rem;
    font-weight: 500;
  }

  .topic-pill.active {
    background: var(--ink);
    color: var(--bg);
    border-color: var(--ink);
  }

  .mode-banner {
    margin: 0;
    padding: 8px 12px;
    border-radius: 6px;
    font-size: 0.85rem;
    border: 1px solid var(--border);
    background: var(--surface-muted);
    color: var(--muted);
  }

  .mode-banner.fallback {
    background: var(--amber-soft);
    border-color: var(--amber);
    color: var(--ink);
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
