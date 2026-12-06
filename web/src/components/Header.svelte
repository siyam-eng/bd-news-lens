<script lang="ts">
  import { formatBstDateTime } from "../lib/dateFormat";
  import type { AuthState, WorkspaceTab } from "../lib/editorialTypes";
  import type { DigestStats, LocalStatus, PipelineStage, UILang } from "../lib/types";
  import BrandLogo from "./BrandLogo.svelte";

  interface Props {
    lang: UILang;
    scheme: "light" | "dark";
    generatedAt?: string | null;
    generatedAtBst: string;
    stats: DigestStats;
    localStatus: LocalStatus | null;
    refreshError: string | null;
    workspace?: WorkspaceTab;
    authState?: AuthState;
    onWorkspaceChange?: (tab: WorkspaceTab) => void;
    onToggleLang: () => void;
    onToggleTheme: () => void;
    onOpenHealth: () => void;
    onRefresh: () => void;
    onOpenAuth?: (mode: "signin" | "signup") => void;
    onOpenProfile?: () => void;
    onOpenAdminUsers?: () => void;
    onSignOut?: () => void;
  }

  let {
    lang,
    scheme,
    generatedAt = null,
    generatedAtBst,
    stats,
    localStatus,
    refreshError,
    workspace = "news",
    authState,
    onWorkspaceChange = () => {},
    onToggleLang,
    onToggleTheme,
    onOpenHealth,
    onRefresh,
    onOpenAuth = () => {},
    onOpenProfile = () => {},
    onOpenAdminUsers = () => {},
    onSignOut = () => {},
  }: Props = $props();

  let menuOpen = $state(false);
  let menuWrapEl: HTMLDivElement | undefined = $state();

  const STAGE_LABELS: Record<PipelineStage, { en: string; bn: string }> = {
    idle: { en: "Idle", bn: "প্রস্তুত" },
    ingesting: { en: "Ingesting portals...", bn: "পোর্টাল সংগ্রহ চলছে..." },
    clustering: { en: "Clustering stories...", bn: "সংবাদ গুচ্ছ তৈরি হচ্ছে..." },
    ranking: { en: "Scoring importance...", bn: "গুরুত্ব নির্ধারণ হচ্ছে..." },
    analyzing: { en: "Analyzing framing...", bn: "দৃষ্টিভঙ্গি বিশ্লেষণ চলছে..." },
    exporting: { en: "Saving snapshot...", bn: "স্ন্যাপশট সংরক্ষণ হচ্ছে..." },
  };

  let allHealthy = $derived(stats.sources_synced >= stats.sources_total);
  let isAdmin = $derived(authState?.isAdmin ?? false);
  let isAuthenticated = $derived(authState?.isAuthenticated ?? false);
  let initials = $derived.by(() => {
    const raw = authState?.user?.display_name?.trim() || "";
    if (!raw) return "U";
    const parts = raw.split(/\s+/);
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return `${parts[0][0] ?? ""}${parts[1][0] ?? ""}`.toUpperCase();
  });
  let formattedUpdatedAt = $derived(
    (generatedAt ? formatBstDateTime(generatedAt, lang) : "") || generatedAtBst
  );
  let stageText = $derived(
    localStatus
      ? STAGE_LABELS[localStatus.stage]?.[lang] ?? localStatus.stage
      : ""
  );

  function handleWindowClick(e: MouseEvent) {
    if (!menuOpen || !menuWrapEl) return;
    if (!menuWrapEl.contains(e.target as Node)) {
      menuOpen = false;
    }
  }
</script>

<svelte:window
  onclick={handleWindowClick}
  onkeydown={(e) => {
    if (e.key === "Escape") menuOpen = false;
  }}
/>

<header class="masthead">
  <div class="masthead-top">
    <div class="brand-block">
      <BrandLogo size={44} />
      <div class="brand-text">
        <div class="brand-title" lang={lang}>
          {lang === "bn" ? "বিডি নিউজ লেন্স" : "BD News Lens"}
        </div>
        <p class="brand-sub" lang={lang}>
          {lang === "bn"
            ? `বাংলাদেশি বাংলা ও ইংরেজি সংবাদ বিশ্লেষণ · হালনাগাদ: ${formattedUpdatedAt}`
            : `Bangla & English press coverage across Bangladesh · Updated: ${formattedUpdatedAt}`}
        </p>
      </div>
    </div>

    <div class="header-controls">
      {#if workspace === "news" && isAdmin}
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

      {#if workspace === "news" && localStatus !== null && isAdmin}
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

      {#if localStatus !== null && authState?.ready}
        {#if isAuthenticated && authState.user}
          <div class="user-menu-wrap" bind:this={menuWrapEl}>
            <button
              type="button"
              class="control-btn user-menu-btn"
              aria-expanded={menuOpen}
              aria-haspopup="menu"
              onclick={() => (menuOpen = !menuOpen)}
            >
              <span class="avatar-chip" aria-hidden="true">{initials}</span>
              <span class="user-label">{authState.user.display_name}</span>
              {#if isAdmin}
                <span class="admin-pill">Admin</span>
              {/if}
            </button>
            {#if menuOpen}
              <div class="user-dropdown" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  class="dropdown-item"
                  onclick={() => {
                    menuOpen = false;
                    onOpenProfile();
                  }}
                >
                  Profile
                </button>
                {#if isAdmin}
                  <button
                    type="button"
                    role="menuitem"
                    class="dropdown-item"
                    onclick={() => {
                      menuOpen = false;
                      onOpenAdminUsers();
                    }}
                  >
                    Manage Users
                  </button>
                {/if}
                {#if authState.authMode !== "local_bypass"}
                  <button
                    type="button"
                    role="menuitem"
                    class="dropdown-item danger"
                    onclick={() => {
                      menuOpen = false;
                      onSignOut();
                    }}
                  >
                    Sign Out
                  </button>
                {/if}
              </div>
            {/if}
          </div>
        {:else}
          <button
            type="button"
            class="control-btn auth-signin-btn"
            onclick={() => onOpenAuth("signin")}
          >
            Sign In
          </button>
          <button
            type="button"
            class="control-btn auth-signup-btn"
            onclick={() => onOpenAuth("signup")}
          >
            Sign Up
          </button>
        {/if}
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
        Editorials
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

  .brand-block {
    display: flex;
    align-items: center;
    gap: 13px;
  }

  .brand-text {
    min-width: 0;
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

  @media (max-width: 520px) {
    .brand-block {
      gap: 10px;
    }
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

  .auth-signup-btn {
    background: var(--brand);
    color: #ffffff;
    border-color: var(--brand);
  }

  .user-menu-wrap {
    position: relative;
  }

  .avatar-chip {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 20px;
    height: 20px;
    border-radius: 999px;
    background: var(--brand-soft);
    color: var(--brand);
    font-size: 0.7rem;
    font-weight: 700;
  }

  .admin-pill {
    font-size: 0.68rem;
    font-weight: 700;
    padding: 1px 6px;
    border-radius: 999px;
    background: var(--brand-soft);
    color: var(--brand);
  }

  .user-dropdown {
    position: absolute;
    right: 0;
    top: calc(100% + 6px);
    min-width: 170px;
    padding: 5px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
    box-shadow: 0 8px 24px rgba(15, 20, 18, 0.14);
    z-index: 40;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .dropdown-item {
    border: none;
    border-radius: 5px;
    background: transparent;
    color: var(--ink);
    text-align: left;
    padding: 7px 10px;
    font-size: 0.85rem;
    cursor: pointer;
  }

  .dropdown-item:hover {
    background: var(--surface-muted);
  }

  .dropdown-item.danger {
    color: var(--crimson);
  }
</style>
