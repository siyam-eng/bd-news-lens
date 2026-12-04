<script lang="ts">
  import type { WorkspaceTab } from "../lib/editorialTypes";
  import type { DigestStats, LocalStatus, PipelineStage, UILang } from "../lib/types";

  interface Props {
    lang: UILang;
    scheme: "light" | "dark";
    generatedAtBst: string;
    stats: DigestStats;
    localStatus: LocalStatus | null;
    refreshError: string | null;
    workspace?: WorkspaceTab;
    onWorkspaceChange?: (tab: WorkspaceTab) => void;
    onToggleLang: () => void;
    onToggleTheme: () => void;
    onOpenHealth: () => void;
    onRefresh: () => void;
  }

  let {
    lang,
    scheme,
    generatedAtBst,
    stats,
    localStatus,
    refreshError,
    workspace = "news",
    onWorkspaceChange = () => {},
    onToggleLang,
    onToggleTheme,
    onOpenHealth,
    onRefresh,
  }: Props = $props();

  const STAGE_LABELS: Record<PipelineStage, { en: string; bn: string }> = {
    idle: { en: "Idle", bn: "প্রস্তুত" },
    ingesting: { en: "Ingesting portals...", bn: "পোর্টাল সংগ্রহ চলছে..." },
    clustering: { en: "Clustering stories...", bn: "সংবাদ গুচ্ছ তৈরি হচ্ছে..." },
    ranking: { en: "Scoring importance...", bn: "গুরুত্ব নির্ধারণ হচ্ছে..." },
    analyzing: { en: "Analyzing framing...", bn: "দৃষ্টিভঙ্গি বিশ্লেষণ চলছে..." },
    exporting: { en: "Saving snapshot...", bn: "স্ন্যাপশট সংরক্ষণ হচ্ছে..." },
  };

  let allHealthy = $derived(stats.sources_synced >= stats.sources_total);
  let stageText = $derived(
    localStatus
      ? STAGE_LABELS[localStatus.stage]?.[lang] ?? localStatus.stage
      : ""
  );
</script>

<header class="masthead">
  <div class="masthead-top">
    <div class="brand-block">
      <div class="brand-title" lang={lang}>
        {lang === "bn" ? "বিডি নিউজ লেন্স" : "BD News Lens"}
      </div>
      <p class="brand-sub" lang={lang}>
        {lang === "bn"
          ? `বাংলাদেশি বাংলা ও ইংরেজি সংবাদ বিশ্লেষণ · হালনাগাদ: ${generatedAtBst}`
          : `Bangla & English press coverage across Bangladesh · Updated: ${generatedAtBst}`}
      </p>
    </div>

    <div class="header-controls">
      {#if workspace === "news"}
        <button
          type="button"
          class="control-btn health-pill"
          class:degraded={!allHealthy}
          onclick={onOpenHealth}
        >
          <span class="dot" aria-hidden="true"></span>
          <span lang={lang}>
            {lang === "bn"
              ? `${stats.sources_synced}/${stats.sources_total} পোর্টাল সক্রিয়`
              : `${stats.sources_synced}/${stats.sources_total} portals synced`}
          </span>
        </button>
      {/if}

      <button
        type="button"
        class="control-btn lang-toggle"
        onclick={onToggleLang}
        aria-label={lang === "en" ? "Switch interface to Bangla" : "Switch interface to English"}
      >
        <span class:active-lang={lang === "en"}>EN</span>
        <span class="sep" aria-hidden="true">|</span>
        <span class:active-lang={lang === "bn"} lang="bn">বাংলা</span>
      </button>

      <button
        type="button"
        class="control-btn theme-btn"
        onclick={onToggleTheme}
        aria-label={scheme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
        title={scheme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
      >
        {scheme === "dark" ? "☀ Light" : "☾ Dark"}
      </button>

      {#if workspace === "news" && localStatus !== null}
        <button
          type="button"
          class="control-btn refresh-btn"
          disabled={localStatus.refreshing}
          onclick={onRefresh}
        >
          {#if localStatus.refreshing}
            <span class="spinner" aria-hidden="true"></span>
            <span>{stageText}</span>
          {:else}
            <span lang={lang}>{lang === "bn" ? "রিফ্রেশ করুন" : "Refresh Now"}</span>
          {/if}
        </button>
      {/if}
    </div>
  </div>

  <nav class="workspace-nav" aria-label="Workspace">
    <div class="workspace-tabs" role="tablist" aria-label="Workspace views">
      <button
        type="button"
        role="tab"
        class="ws-tab"
        class:active={workspace === "news"}
        aria-selected={workspace === "news"}
        onclick={() => onWorkspaceChange("news")}
      >
        News
      </button>
      <button
        type="button"
        role="tab"
        class="ws-tab"
        class:active={workspace === "editorials"}
        aria-selected={workspace === "editorials"}
        onclick={() => onWorkspaceChange("editorials")}
      >
        BCS Editorials
      </button>
      <button
        type="button"
        role="tab"
        class="ws-tab"
        class:active={workspace === "notebook"}
        aria-selected={workspace === "notebook"}
        onclick={() => onWorkspaceChange("notebook")}
      >
        Essay Notebook
      </button>
    </div>
  </nav>

  {#if workspace === "news" && refreshError}
    <p class="refresh-error" role="alert">{refreshError}</p>
  {/if}
</header>

<style>
  .masthead {
    padding: 20px 0 16px;
    border-bottom: 2px solid var(--ink);
  }

  .masthead-top {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-end;
    gap: 16px;
  }

  .brand-title {
    font-family: var(--font-serif);
    font-size: clamp(1.65rem, 3vw, 2.25rem);
    font-weight: 700;
    letter-spacing: -0.02em;
    line-height: 1.15;
  }

  .brand-sub {
    margin: 4px 0 0;
    color: var(--muted);
    font-size: 0.9rem;
  }

  .header-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }

  .control-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 12px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    cursor: pointer;
    font-size: 0.85rem;
    font-weight: 500;
  }

  .control-btn:hover:not(:disabled) {
    border-color: var(--brand);
  }

  .control-btn:disabled {
    opacity: 0.72;
    cursor: progress;
  }

  .health-pill .dot {
    width: 8px;
    height: 8px;
    border-radius: 999px;
    background: var(--brand);
  }

  .health-pill.degraded {
    background: var(--amber-soft);
    border-color: var(--amber);
  }

  .health-pill.degraded .dot {
    background: var(--amber);
  }

  .lang-toggle .active-lang {
    color: var(--brand);
    font-weight: 700;
  }

  .lang-toggle .sep {
    color: var(--muted);
  }

  .refresh-btn {
    background: var(--brand);
    color: #ffffff;
    border-color: var(--brand);
  }

  .refresh-btn:hover:not(:disabled) {
    filter: brightness(1.06);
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

  .refresh-error {
    margin: 10px 0 0;
    padding: 8px 12px;
    border-radius: 6px;
    background: var(--crimson-soft);
    color: var(--crimson);
    font-size: 0.85rem;
  }

  .workspace-nav {
    margin-top: 14px;
    display: flex;
    align-items: center;
  }

  .workspace-tabs {
    display: inline-flex;
    flex-wrap: wrap;
    gap: 4px;
    padding: 4px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface-muted);
  }

  .ws-tab {
    border: none;
    border-radius: 6px;
    padding: 6px 14px;
    background: transparent;
    color: var(--muted);
    font-size: 0.88rem;
    font-weight: 600;
    cursor: pointer;
    transition: background-color 0.15s ease, color 0.15s ease;
  }

  .ws-tab:hover {
    color: var(--ink);
  }

  .ws-tab.active {
    background: var(--surface);
    color: var(--brand);
    box-shadow: 0 1px 2px rgba(15, 20, 18, 0.08);
  }
</style>
