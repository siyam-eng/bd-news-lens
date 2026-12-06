<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import { getEditorialSession } from "../../lib/editorialSession";
  import {
    NOTE_TYPE_META,
    NOTE_TYPE_ORDER,
    type BcsThemeMeta,
    type NotebookAnnotationItem,
    type NoteType,
  } from "../../lib/editorialTypes";

  interface Props {
    isAuthenticated?: boolean;
    onOpenAuth?: (mode: "signin" | "signup") => void;
    onOpenArticle: (articleId: string, annotationId: string) => void;
  }

  let {
    isAuthenticated = true,
    onOpenAuth = () => {},
    onOpenArticle,
  }: Props = $props();

  let exporting = $state(false);

  let themes: BcsThemeMeta[] = $state([]);
  let rawAnnotations: NotebookAnnotationItem[] = $state([]);
  let loading = $state(true);
  let refreshingList = $state(false);
  let error: string | null = $state(null);

  let selectedTheme = $state("all"); // "all" | "untagged" | themeId
  let selectedNoteType: "all" | NoteType = $state("all");
  let searchQuery = $state("");
  let viewMode: "grouped" | "recent" = $state("grouped");

  let editingId: string | null = $state(null);
  let editNoteType: NoteType = $state("note");
  let editThemeId = $state("");
  let editNoteBody = $state("");
  let confirmingDeleteId: string | null = $state(null);
  let actionError: string | null = $state(null);

  const session = getEditorialSession();
  let requestSeq = 0;
  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  let destroyed = false;

  let themeMap = $derived(new Map(themes.map((t) => [t.id, t])));

  let visibleAnnotations = $derived(
    selectedTheme === "untagged"
      ? rawAnnotations.filter((item) => !item.theme_id)
      : rawAnnotations
  );

  let groupedSections = $derived.by(() => {
    const buckets = new Map<string, NotebookAnnotationItem[]>();
    for (const item of visibleAnnotations) {
      const key = item.theme_id && themeMap.has(item.theme_id) ? item.theme_id : "__untagged__";
      const list = buckets.get(key) ?? [];
      list.push(item);
      buckets.set(key, list);
    }

    const sections: Array<{
      id: string;
      label: string;
      description: string;
      color: string;
      items: NotebookAnnotationItem[];
    }> = [];

    for (const t of themes) {
      const items = buckets.get(t.id);
      if (items && items.length > 0) {
        sections.push({
          id: t.id,
          label: t.label,
          description: t.description,
          color: t.color,
          items,
        });
      }
    }

    const untagged = buckets.get("__untagged__");
    if (untagged && untagged.length > 0) {
      sections.push({
        id: "__untagged__",
        label: "Untagged / General",
        description: "Highlights and vocabulary notes not yet assigned to a BCS theme",
        color: "var(--muted)",
        items: untagged,
      });
    }

    return sections;
  });

  let exportUrl = $derived(
    session.buildExportMarkdownUrl({
      theme:
        selectedTheme !== "all" && selectedTheme !== "untagged"
          ? selectedTheme
          : undefined,
      note_type: selectedNoteType === "all" ? undefined : selectedNoteType,
      q: searchQuery.trim() || undefined,
    })
  );

  async function handleExportMarkdown() {
    if (exporting) return;
    exporting = true;
    actionError = null;
    try {
      await session.exportNotebookMarkdown(
        {
          theme: selectedTheme !== "all" ? selectedTheme : undefined,
          note_type: selectedNoteType === "all" ? undefined : selectedNoteType,
          q: searchQuery.trim() || undefined,
        },
        themes
      );
    } catch (err) {
      actionError = err instanceof Error ? err.message : "Failed to export Markdown";
    } finally {
      exporting = false;
    }
  }

  function buildNotebookCacheKey(): string {
    return session.buildNotebookCacheKey({
      theme: selectedTheme,
      noteType: selectedNoteType,
      q: searchQuery,
    });
  }

  async function loadNotebook() {
    const seq = ++requestSeq;
    const cacheKey = buildNotebookCacheKey();
    const cached = session.getCachedNotebook(cacheKey);
    error = null;
    if (cached) {
      rawAnnotations = cached;
      loading = false;
      refreshingList = true;
    } else if (rawAnnotations.length > 0) {
      refreshingList = true;
    } else {
      loading = true;
    }
    try {
      const items = await session.loadNotebook(
        {
          theme:
            selectedTheme !== "all" && selectedTheme !== "untagged"
              ? selectedTheme
              : undefined,
          note_type: selectedNoteType === "all" ? undefined : selectedNoteType,
          q: searchQuery.trim() || undefined,
        },
        cacheKey
      );
      if (destroyed || seq !== requestSeq) return;
      rawAnnotations = items;
    } catch (err) {
      if (destroyed || seq !== requestSeq) return;
      error = err instanceof Error ? err.message : "Failed to load notebook annotations";
    } finally {
      if (!destroyed && seq === requestSeq) {
        loading = false;
        refreshingList = false;
      }
    }
  }

  function handleSearchInput(value: string) {
    searchQuery = value;
    if (searchTimer !== null) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      void loadNotebook();
    }, 150);
  }

  function handleSearchSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (searchTimer !== null) {
      clearTimeout(searchTimer);
      searchTimer = null;
    }
    void loadNotebook();
  }

  function startEdit(item: NotebookAnnotationItem) {
    editingId = item.id;
    editNoteType = item.note_type;
    editThemeId = item.theme_id ?? "";
    editNoteBody = item.note_body;
    confirmingDeleteId = null;
    actionError = null;
  }

  function saveEdit(e: SubmitEvent, id: string) {
    e.preventDefault();
    const cacheKey = buildNotebookCacheKey();
    const snapshot = rawAnnotations.find((item) => item.id === id) ?? null;
    const payload = {
      note_type: editNoteType,
      theme_id: editThemeId ? editThemeId : null,
      note_body: editNoteBody.trim(),
    };
    editingId = null;
    actionError = null;

    void session.updateNotebookAnnotation(id, payload, cacheKey, rawAnnotations).then((res) => {
      if (destroyed) return;
      if (!res.ok) {
        actionError = res.error ?? "Failed to update note";
        if (cacheKey === buildNotebookCacheKey() && !session.getCachedNotebook(cacheKey)) {
          if (snapshot) {
            rawAnnotations = rawAnnotations.map((item) => (item.id === id ? snapshot : item));
          }
          void loadNotebook();
        }
      }
    });
  }

  function confirmDelete(id: string) {
    const cacheKey = buildNotebookCacheKey();
    const snapshotIndex = rawAnnotations.findIndex((item) => item.id === id);
    const snapshot = snapshotIndex !== -1 ? rawAnnotations[snapshotIndex] : null;
    const prevNeighborId = snapshotIndex > 0 ? rawAnnotations[snapshotIndex - 1].id : null;
    const nextNeighborId =
      snapshotIndex !== -1 && snapshotIndex + 1 < rawAnnotations.length
        ? rawAnnotations[snapshotIndex + 1].id
        : null;
    if (confirmingDeleteId === id) confirmingDeleteId = null;
    if (editingId === id) editingId = null;
    actionError = null;

    void session.deleteNotebookAnnotation(id, cacheKey, rawAnnotations).then((res) => {
      if (destroyed) return;
      if (!res.ok) {
        actionError = res.error ?? "Failed to delete note";
        if (cacheKey === buildNotebookCacheKey() && !session.getCachedNotebook(cacheKey)) {
          if (snapshot && !rawAnnotations.some((item) => item.id === snapshot.id)) {
            const restored = [...rawAnnotations];
            const prevIdx =
              prevNeighborId !== null ? restored.findIndex((item) => item.id === prevNeighborId) : -1;
            const nextIdx =
              nextNeighborId !== null ? restored.findIndex((item) => item.id === nextNeighborId) : -1;
            if (prevIdx !== -1) {
              restored.splice(prevIdx + 1, 0, snapshot);
            } else if (nextIdx !== -1) {
              restored.splice(nextIdx, 0, snapshot);
            } else {
              restored.splice(Math.min(snapshotIndex, restored.length), 0, snapshot);
            }
            rawAnnotations = restored;
          }
          void loadNotebook();
        }
      }
    });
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
      themes = existingMeta.themes;
    }
    const unsubscribe = session.subscribe(() => {
      if (destroyed) return;
      const latestMeta = session.getCachedMeta();
      if (latestMeta) {
        themes = latestMeta.themes;
      }
      const cached = session.getCachedNotebook(buildNotebookCacheKey());
      if (cached && !loading) {
        rawAnnotations = cached;
      }
    });
    void (async () => {
      try {
        const [meta] = await Promise.all([
          session.fetchMeta().catch(() => null),
          loadNotebook(),
        ]);
        if (!destroyed && meta) {
          themes = meta.themes;
        }
      } catch (err) {
        if (!destroyed) {
          error = err instanceof Error ? err.message : "Failed to load Essay Notebook";
          loading = false;
        }
      }
    })();
    return unsubscribe;
  });

  onDestroy(() => {
    destroyed = true;
    if (searchTimer !== null) clearTimeout(searchTimer);
  });
</script>

{#snippet noteCard(item: NotebookAnnotationItem)}
  {@const meta = NOTE_TYPE_META[item.note_type]}
  {@const themeMeta = item.theme_id ? themeMap.get(item.theme_id) : undefined}
  <article class="notebook-card">
    {#if editingId === item.id}
      <form class="edit-form" onsubmit={(e) => saveEdit(e, item.id)}>
        <blockquote class="note-quote {meta.cssClass}">{item.quote_text}</blockquote>

        <div class="edit-row">
          <label class="edit-field">
            <span class="edit-label">Note Type</span>
            <select class="edit-input" bind:value={editNoteType}>
              {#each NOTE_TYPE_ORDER as id (id)}
                <option value={id}>{NOTE_TYPE_META[id].label}</option>
              {/each}
            </select>
          </label>

          <label class="edit-field">
            <span class="edit-label">BCS Theme</span>
            <select class="edit-input" bind:value={editThemeId}>
              <option value="">Untagged / General</option>
              {#each themes as t (t.id)}
                <option value={t.id}>{t.label}</option>
              {/each}
            </select>
          </label>
        </div>

        <label class="edit-field">
          <span class="edit-label">Note</span>
          <textarea class="edit-textarea" rows={3} bind:value={editNoteBody}></textarea>
        </label>

        <div class="edit-actions">
          <button
            type="button"
            class="btn-sm"
            onclick={() => (editingId = null)}
          >
            Cancel
          </button>
          <button type="submit" class="btn-sm primary">
            Save
          </button>
        </div>
      </form>
    {:else}
      <div class="card-top">
        <div class="card-badges">
          <span class="type-tag {meta.cssClass}">{meta.label}</span>
          {#if themeMeta}
            <span class="theme-tag" style:--theme-color={themeMeta.color}>
              {themeMeta.label}
            </span>
          {:else}
            <span class="theme-tag untagged">Untagged</span>
          {/if}
        </div>

        <div class="card-actions">
          {#if confirmingDeleteId === item.id}
            <span class="confirm-text">Delete note?</span>
            <button
              type="button"
              class="btn-sm danger"
              onclick={() => confirmDelete(item.id)}
            >
              Confirm
            </button>
            <button
              type="button"
              class="btn-sm"
              onclick={() => (confirmingDeleteId = null)}
            >
              Cancel
            </button>
          {:else}
            <button type="button" class="btn-link" onclick={() => startEdit(item)}>Edit</button>
            <button
              type="button"
              class="btn-link danger-text"
              onclick={() => {
                confirmingDeleteId = item.id;
                editingId = null;
              }}
            >
              Delete
            </button>
          {/if}
        </div>
      </div>

      <blockquote class="note-quote {meta.cssClass}">{item.quote_text}</blockquote>

      {#if item.note_body}
        <p class="note-body">{item.note_body}</p>
      {/if}

      <div class="card-source-row">
        <button
          type="button"
          class="source-citation-btn"
          onmouseenter={() => session.prefetchArticle(item.article_id)}
          onfocusin={() => session.prefetchArticle(item.article_id)}
          onclick={() => onOpenArticle(item.article_id, item.id)}
        >
          <span class="citation-title">{item.article_title}</span>
          <span class="citation-meta">
            {item.source_name} · {item.scope === "bangladesh" ? "Bangladesh" : "International"} ·
            {formatDate(item.published_at)} · ¶{item.paragraph_index + 1}
          </span>
        </button>
      </div>
    {/if}
  </article>
{/snippet}

<section class="essay-notebook" aria-label="Essay Notebook">
  <div class="notebook-header">
    <div>
      <h1 class="notebook-title">Essay Notebook</h1>
      <p class="notebook-sub">
        Saved statistics, policy concepts, quotable arguments, and vocabulary organized for BCS
        essays
        {#if !loading}
          · <span>{visibleAnnotations.length} {visibleAnnotations.length === 1 ? "note" : "notes"}</span>
        {/if}
      </p>
    </div>

    <button
      type="button"
      class="export-link"
      data-export-url={exportUrl}
      disabled={exporting}
      onclick={() => void handleExportMarkdown()}
    >
      {exporting ? "Exporting..." : "Export Markdown (.md)"}
    </button>
  </div>

  {#if !isAuthenticated}
    <div class="visitor-notebook-banner" role="region" aria-label="Sync local notes">
      <div>
        <strong>Saved locally in this browser.</strong>
        Create an account or sign in to sync your highlights and study notes across devices.
      </div>
      <div class="visitor-banner-actions">
        <button type="button" class="btn-sm" onclick={() => onOpenAuth("signin")}>
          Sign In
        </button>
        <button type="button" class="btn-sm primary" onclick={() => onOpenAuth("signup")}>
          Create Account
        </button>
      </div>
    </div>
  {/if}

  <div class="filters-panel">
    <div class="filter-row">
      <label class="filter-field">
        <span class="filter-label">BCS Essay Theme</span>
        <select
          class="filter-select"
          aria-label="Filter by BCS Essay Theme"
          value={selectedTheme}
          onchange={(e) => {
            selectedTheme = (e.currentTarget as HTMLSelectElement).value;
            void loadNotebook();
          }}
        >
          <option value="all">All Themes</option>
          {#each themes as t (t.id)}
            <option value={t.id}>{t.label}</option>
          {/each}
          <option value="untagged">Untagged</option>
        </select>
      </label>

      <label class="filter-field">
        <span class="filter-label">Note Type</span>
        <select
          class="filter-select"
          aria-label="Filter by Note Type"
          value={selectedNoteType}
          onchange={(e) => {
            selectedNoteType = (e.currentTarget as HTMLSelectElement).value as "all" | NoteType;
            void loadNotebook();
          }}
        >
          <option value="all">All Types</option>
          {#each NOTE_TYPE_ORDER as id (id)}
            <option value={id}>{NOTE_TYPE_META[id].label}</option>
          {/each}
        </select>
      </label>

      <form class="search-form" onsubmit={handleSearchSubmit}>
        <label class="filter-field">
          <span class="filter-label">Search Notes</span>
          <input
            type="search"
            class="search-input"
            value={searchQuery}
            placeholder="Search quotes, notes, or article titles..."
            oninput={(e) => handleSearchInput((e.currentTarget as HTMLInputElement).value)}
          />
        </label>
      </form>

      <div class="view-toggle" role="group" aria-label="Notebook view mode">
        <button
          type="button"
          class="toggle-btn"
          class:active={viewMode === "grouped"}
          aria-pressed={viewMode === "grouped"}
          onclick={() => (viewMode = "grouped")}
        >
          Group by BCS Theme
        </button>
        <button
          type="button"
          class="toggle-btn"
          class:active={viewMode === "recent"}
          aria-pressed={viewMode === "recent"}
          onclick={() => (viewMode = "recent")}
        >
          Recent First
        </button>
      </div>
    </div>
  </div>

  {#if error}
    <p class="error-banner" role="alert">{error}</p>
  {/if}

  {#if actionError}
    <p class="error-banner" role="alert">{actionError}</p>
  {/if}

  {#if loading && rawAnnotations.length === 0}
    <div class="state-card">Loading saved notes...</div>
  {:else if visibleAnnotations.length === 0 && !refreshingList}
    <div class="state-card">
      <p class="empty-heading">No highlights or essay notes match these filters.</p>
      <p class="empty-copy">
        Open an editorial in <strong>Editorials</strong> and click any word or sentence to build
        your essay notebook.
      </p>
    </div>
  {:else if viewMode === "grouped"}
    <div class="grouped-sections">
      {#each groupedSections as section (section.id)}
        <section class="theme-section" aria-label={section.label}>
          <header class="section-header" style:--section-color={section.color}>
            <div>
              <h2 class="section-title">{section.label}</h2>
              <p class="section-desc">{section.description}</p>
            </div>
            <span class="section-count">{section.items.length}</span>
          </header>

          <div class="cards-stack">
            {#each section.items as item (item.id)}
              {@render noteCard(item)}
            {/each}
          </div>
        </section>
      {/each}
    </div>
  {:else}
    <div class="cards-stack">
      {#each visibleAnnotations as item (item.id)}
        {@render noteCard(item)}
      {/each}
    </div>
  {/if}
</section>

<style>
  .essay-notebook {
    padding-top: 18px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .notebook-header {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-end;
    gap: 12px;
  }

  .notebook-title {
    margin: 0;
    font-family: var(--font-serif);
    font-size: 1.5rem;
    line-height: 1.2;
  }

  .notebook-sub {
    margin: 4px 0 0;
    color: var(--muted);
    font-size: 0.88rem;
  }

  .export-link {
    display: inline-flex;
    align-items: center;
    padding: 7px 14px;
    border: 1px solid var(--brand);
    border-radius: 6px;
    background: var(--brand);
    color: #ffffff;
    font-size: 0.86rem;
    font-weight: 600;
    text-decoration: none;
  }

  .export-link:hover {
    filter: brightness(1.06);
  }

  .filters-panel {
    padding: 12px 14px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
  }

  .filter-row {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: 10px;
  }

  .filter-field {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .filter-label {
    font-size: 0.74rem;
    font-weight: 600;
    color: var(--muted);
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
    flex: 1 1 220px;
  }

  .search-input {
    width: 100%;
  }

  .view-toggle {
    display: inline-flex;
    border: 1px solid var(--border);
    border-radius: 6px;
    overflow: hidden;
    background: var(--surface-muted);
    margin-inline-start: auto;
  }

  .toggle-btn {
    border: none;
    background: transparent;
    padding: 6px 11px;
    font-size: 0.82rem;
    font-weight: 600;
    color: var(--muted);
    cursor: pointer;
  }

  .toggle-btn.active {
    background: var(--surface);
    color: var(--brand);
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
    margin: 0;
    font-size: 0.88rem;
  }

  .grouped-sections {
    display: flex;
    flex-direction: column;
    gap: 20px;
  }

  .theme-section {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .section-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 10px 14px;
    border: 1px solid var(--border);
    border-inline-start: 4px solid var(--section-color, var(--brand));
    border-radius: 8px;
    background: var(--surface);
  }

  .section-title {
    margin: 0;
    font-family: var(--font-serif);
    font-size: 1.1rem;
  }

  .section-desc {
    margin: 2px 0 0;
    font-size: 0.8rem;
    color: var(--muted);
  }

  .section-count {
    font-size: 0.8rem;
    font-weight: 700;
    padding: 2px 9px;
    border-radius: 999px;
    background: var(--surface-muted);
    color: var(--ink);
  }

  .cards-stack {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .notebook-card {
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--surface);
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .card-top {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }

  .card-badges {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    font-size: 0.75rem;
  }

  .type-tag {
    padding: 2px 8px;
    border-radius: 999px;
    font-weight: 700;
    background: var(--surface-muted);
  }

  .type-tag.hl-data_stat {
    background: var(--hl-data-bg);
  }

  .type-tag.hl-policy_concept {
    background: var(--hl-policy-bg);
  }

  .type-tag.hl-argument_quote {
    background: var(--hl-arg-bg);
  }

  .type-tag.hl-vocabulary {
    background: var(--hl-vocab-bg);
  }

  .type-tag.hl-note {
    background: var(--hl-note-bg);
  }

  .theme-tag {
    padding: 2px 8px;
    border-radius: 999px;
    font-weight: 600;
    background: var(--bg);
    border: 1px solid var(--border);
    border-inline-start: 3px solid var(--theme-color, var(--brand));
  }

  .theme-tag.untagged {
    color: var(--muted);
    border-inline-start-color: var(--muted);
  }

  .card-actions {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  .confirm-text {
    font-size: 0.76rem;
    font-weight: 600;
    color: var(--crimson);
  }

  .btn-link {
    border: none;
    background: transparent;
    padding: 2px 4px;
    font-size: 0.78rem;
    font-weight: 600;
    color: var(--muted);
    cursor: pointer;
  }

  .btn-link:hover {
    color: var(--ink);
  }

  .btn-link.danger-text {
    color: var(--crimson);
  }

  .note-quote {
    margin: 0;
    padding: 7px 11px;
    border-radius: 6px;
    font-family: var(--font-serif);
    font-size: 0.96rem;
    line-height: 1.5;
    border-inline-start: 3px solid var(--brand);
    background: var(--bg);
  }

  .note-quote.hl-data_stat {
    border-inline-start-color: var(--hl-data-line);
  }

  .note-quote.hl-policy_concept {
    border-inline-start-color: var(--hl-policy-line);
  }

  .note-quote.hl-argument_quote {
    border-inline-start-color: var(--hl-arg-line);
  }

  .note-quote.hl-vocabulary {
    border-inline-start-color: var(--hl-vocab-line);
  }

  .note-quote.hl-note {
    border-inline-start-color: var(--hl-note-line);
  }

  .note-body {
    margin: 0;
    font-size: 0.9rem;
    line-height: 1.5;
    white-space: pre-wrap;
  }

  .card-source-row {
    border-top: 1px solid var(--border);
    padding-top: 8px;
  }

  .source-citation-btn {
    border: none;
    background: transparent;
    padding: 0;
    text-align: left;
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 2px;
    width: 100%;
  }

  .citation-title {
    font-family: var(--font-serif);
    font-size: 0.94rem;
    font-weight: 600;
    color: var(--brand);
  }

  .source-citation-btn:hover .citation-title {
    text-decoration: underline;
  }

  .citation-meta {
    font-size: 0.78rem;
    color: var(--muted);
  }

  .edit-form {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .edit-row {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }

  @media (max-width: 600px) {
    .edit-row {
      grid-template-columns: 1fr;
    }
  }

  .edit-field {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .edit-label {
    font-size: 0.74rem;
    font-weight: 600;
    color: var(--muted);
  }

  .edit-input,
  .edit-textarea {
    width: 100%;
    padding: 6px 9px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    font-size: 0.85rem;
  }

  .edit-textarea {
    resize: vertical;
  }

  .edit-actions {
    display: flex;
    justify-content: flex-end;
    gap: 6px;
  }

  .btn-sm {
    padding: 5px 11px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--surface-muted);
    font-size: 0.78rem;
    font-weight: 600;
    cursor: pointer;
  }

  .btn-sm.primary {
    background: var(--brand);
    border-color: var(--brand);
    color: #ffffff;
  }

  .btn-sm.danger {
    background: var(--crimson);
    border-color: var(--crimson);
    color: #ffffff;
  }

  .visitor-notebook-banner {
    padding: 12px 14px;
    border: 1px solid var(--brand);
    border-radius: 8px;
    background: var(--brand-soft);
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    font-size: 0.87rem;
  }

  .visitor-banner-actions {
    display: flex;
    gap: 8px;
  }
</style>
