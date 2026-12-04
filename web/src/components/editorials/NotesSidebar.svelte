<script lang="ts">
  import {
    NOTE_TYPE_META,
    NOTE_TYPE_ORDER,
    type BcsThemeMeta,
    type EditorialAnnotation,
    type NoteType,
    type UpdateAnnotationInput,
  } from "../../lib/editorialTypes";

  interface Props {
    annotations: EditorialAnnotation[];
    themes: BcsThemeMeta[];
    activeAnnotationId: string | null;
    onSelectAnnotation: (id: string) => void;
    onUpdateAnnotation: (id: string, input: UpdateAnnotationInput) => Promise<void> | void;
    onDeleteAnnotation: (id: string) => Promise<void> | void;
  }

  let {
    annotations,
    themes,
    activeAnnotationId,
    onSelectAnnotation,
    onUpdateAnnotation,
    onDeleteAnnotation,
  }: Props = $props();

  let activeFilter: NoteType | "all" = $state("all");
  let editingId: string | null = $state(null);
  let editNoteType: NoteType = $state("note");
  let editThemeId: string = $state("");
  let editNoteBody: string = $state("");
  let confirmingDeleteId: string | null = $state(null);
  let busyId: string | null = $state(null);
  let actionError: string | null = $state(null);

  let themeMap = $derived(new Map(themes.map((t) => [t.id, t])));

  let sortedAnnotations = $derived(
    [...annotations].sort(
      (a, b) =>
        a.paragraph_index - b.paragraph_index ||
        a.start_offset - b.start_offset ||
        a.end_offset - b.end_offset
    )
  );

  let countByType = $derived.by(() => {
    const counts: Record<NoteType, number> = {
      data_stat: 0,
      policy_concept: 0,
      argument_quote: 0,
      vocabulary: 0,
      note: 0,
    };
    for (const ann of annotations) {
      counts[ann.note_type] = (counts[ann.note_type] ?? 0) + 1;
    }
    return counts;
  });

  let filteredAnnotations = $derived(
    activeFilter === "all"
      ? sortedAnnotations
      : sortedAnnotations.filter((ann) => ann.note_type === activeFilter)
  );

  function startEdit(ann: EditorialAnnotation) {
    editingId = ann.id;
    editNoteType = ann.note_type;
    editThemeId = ann.theme_id ?? "";
    editNoteBody = ann.note_body;
    confirmingDeleteId = null;
    actionError = null;
  }

  function cancelEdit() {
    editingId = null;
    actionError = null;
  }

  async function saveEdit(e: SubmitEvent, id: string) {
    e.preventDefault();
    if (busyId) return;
    busyId = id;
    actionError = null;
    try {
      await onUpdateAnnotation(id, {
        note_type: editNoteType,
        theme_id: editThemeId ? editThemeId : null,
        note_body: editNoteBody.trim(),
      });
      editingId = null;
    } catch (err) {
      actionError = err instanceof Error ? err.message : "Failed to update annotation";
    } finally {
      busyId = null;
    }
  }

  async function confirmDelete(id: string) {
    if (busyId) return;
    busyId = id;
    actionError = null;
    try {
      await onDeleteAnnotation(id);
      if (confirmingDeleteId === id) confirmingDeleteId = null;
      if (editingId === id) editingId = null;
    } catch (err) {
      actionError = err instanceof Error ? err.message : "Failed to delete annotation";
    } finally {
      busyId = null;
    }
  }
</script>

<aside class="notes-sidebar" aria-label="Editorial notes and highlights">
  <div class="sidebar-header">
    <h2 class="sidebar-title">Notes & Highlights</h2>
    <span class="count-pill">{annotations.length}</span>
  </div>

  <div class="filter-pills" role="group" aria-label="Filter annotations by type">
    <button
      type="button"
      class="filter-pill"
      class:active={activeFilter === "all"}
      aria-pressed={activeFilter === "all"}
      onclick={() => (activeFilter = "all")}
    >
      All ({annotations.length})
    </button>
    {#each NOTE_TYPE_ORDER as typeId (typeId)}
      {@const meta = NOTE_TYPE_META[typeId]}
      <button
        type="button"
        class="filter-pill"
        class:active={activeFilter === typeId}
        aria-pressed={activeFilter === typeId}
        onclick={() => (activeFilter = typeId)}
      >
        {meta.shortLabel} ({countByType[typeId]})
      </button>
    {/each}
  </div>

  {#if actionError}
    <p class="sidebar-error" role="alert">{actionError}</p>
  {/if}

  {#if annotations.length === 0}
    <div class="empty-state">
      <p class="empty-title">No highlights or notes yet.</p>
      <p class="empty-hint">
        Click a word for vocabulary, double-click or Shift+click a sentence, or drag-select any
        passage to save BCS essay material.
      </p>
    </div>
  {:else if filteredAnnotations.length === 0}
    <div class="empty-state">
      <p class="empty-title">No {NOTE_TYPE_META[activeFilter as NoteType].label} notes.</p>
      <button type="button" class="reset-btn" onclick={() => (activeFilter = "all")}>
        Show all notes
      </button>
    </div>
  {:else}
    <ul class="notes-list">
      {#each filteredAnnotations as ann (ann.id)}
        {@const meta = NOTE_TYPE_META[ann.note_type]}
        {@const theme = ann.theme_id ? themeMap.get(ann.theme_id) : undefined}
        {@const isActive = ann.id === activeAnnotationId}
        <li
          class="note-card"
          class:active={isActive}
          aria-current={isActive ? "true" : undefined}
        >
          {#if editingId === ann.id}
            <form class="edit-form" onsubmit={(e) => saveEdit(e, ann.id)}>
              <blockquote class="note-quote {meta.cssClass}">{ann.quote_text}</blockquote>

              <label class="edit-field">
                <span class="edit-label">Type</span>
                <select class="edit-input" bind:value={editNoteType}>
                  {#each NOTE_TYPE_ORDER as id (id)}
                    <option value={id}>{NOTE_TYPE_META[id].label}</option>
                  {/each}
                </select>
              </label>

              {#if themes.length > 0}
                <label class="edit-field">
                  <span class="edit-label">BCS Theme</span>
                  <select class="edit-input" bind:value={editThemeId}>
                    <option value="">None / General</option>
                    {#each themes as t (t.id)}
                      <option value={t.id}>{t.label}</option>
                    {/each}
                  </select>
                </label>
              {/if}

              <label class="edit-field">
                <span class="edit-label">Note</span>
                <textarea class="edit-textarea" rows={3} bind:value={editNoteBody}></textarea>
              </label>

              <div class="edit-actions">
                <button
                  type="button"
                  class="btn-sm"
                  onclick={cancelEdit}
                  disabled={busyId === ann.id}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  class="btn-sm primary"
                  disabled={busyId === ann.id}
                >
                  {busyId === ann.id ? "Saving..." : "Save"}
                </button>
              </div>
            </form>
          {:else}
            <button
              type="button"
              class="note-select-btn"
              onclick={() => onSelectAnnotation(ann.id)}
            >
              <div class="note-meta-row">
                <span class="type-tag {meta.cssClass}">{meta.shortLabel}</span>
                {#if theme}
                  <span class="theme-tag" style:--theme-color={theme.color}>{theme.label}</span>
                {/if}
                <span class="para-num">¶{ann.paragraph_index + 1}</span>
              </div>

              <blockquote class="note-quote {meta.cssClass}">
                {ann.quote_text}
              </blockquote>

              {#if ann.note_body}
                <p class="note-body">{ann.note_body}</p>
              {/if}
            </button>

            <div class="card-actions">
              {#if confirmingDeleteId === ann.id}
                <span class="confirm-label">Delete this note?</span>
                <button
                  type="button"
                  class="btn-sm danger"
                  disabled={busyId === ann.id}
                  onclick={() => confirmDelete(ann.id)}
                >
                  {busyId === ann.id ? "Deleting..." : "Confirm"}
                </button>
                <button
                  type="button"
                  class="btn-sm"
                  disabled={busyId === ann.id}
                  onclick={() => (confirmingDeleteId = null)}
                >
                  Cancel
                </button>
              {:else}
                <button type="button" class="btn-link" onclick={() => startEdit(ann)}>
                  Edit
                </button>
                <button
                  type="button"
                  class="btn-link danger-text"
                  onclick={() => {
                    confirmingDeleteId = ann.id;
                    editingId = null;
                  }}
                >
                  Delete
                </button>
              {/if}
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</aside>

<style>
  .notes-sidebar {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  .sidebar-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }

  .sidebar-title {
    margin: 0;
    font-size: 0.98rem;
    font-family: var(--font-serif);
  }

  .count-pill {
    font-size: 0.76rem;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 999px;
    background: var(--surface-muted);
    color: var(--muted);
  }

  .filter-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }

  .filter-pill {
    border: 1px solid var(--border);
    background: var(--surface-muted);
    border-radius: 999px;
    padding: 3px 9px;
    font-size: 0.74rem;
    font-weight: 600;
    cursor: pointer;
    color: var(--muted);
  }

  .filter-pill.active {
    background: var(--brand-soft);
    border-color: var(--brand);
    color: var(--brand);
  }

  .sidebar-error {
    margin: 0;
    padding: 6px 9px;
    border-radius: 6px;
    font-size: 0.8rem;
    color: var(--crimson);
    background: var(--crimson-soft);
  }

  .empty-state {
    padding: 18px 12px;
    text-align: center;
    border: 1px dashed var(--border);
    border-radius: 8px;
    color: var(--muted);
  }

  .empty-title {
    margin: 0 0 6px;
    font-weight: 600;
    color: var(--ink);
    font-size: 0.88rem;
  }

  .empty-hint {
    margin: 0;
    font-size: 0.8rem;
    line-height: 1.45;
  }

  .reset-btn {
    margin-top: 6px;
    padding: 5px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface-muted);
    font-size: 0.8rem;
    font-weight: 600;
    cursor: pointer;
  }

  .notes-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .note-card {
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px;
    background: var(--bg);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .note-card.active {
    border-color: var(--brand);
    box-shadow: 0 0 0 2px var(--brand-soft);
  }

  .note-select-btn {
    border: none;
    background: transparent;
    padding: 0;
    text-align: left;
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 6px;
    width: 100%;
  }

  .note-meta-row {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 5px;
    font-size: 0.72rem;
  }

  .type-tag {
    padding: 2px 7px;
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
    padding: 2px 7px;
    border-radius: 999px;
    font-weight: 600;
    background: var(--surface);
    border: 1px solid var(--border);
    border-inline-start: 3px solid var(--theme-color, var(--brand));
  }

  .para-num {
    margin-inline-start: auto;
    color: var(--muted);
    font-weight: 600;
  }

  .note-quote {
    margin: 0;
    padding: 5px 8px;
    border-radius: 5px;
    font-family: var(--font-serif);
    font-size: 0.86rem;
    line-height: 1.45;
    border-inline-start: 3px solid var(--brand);
    background: var(--surface);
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
    font-size: 0.84rem;
    line-height: 1.45;
    white-space: pre-wrap;
  }

  .card-actions {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
    border-top: 1px solid var(--border);
    padding-top: 6px;
  }

  .confirm-label {
    font-size: 0.76rem;
    color: var(--crimson);
    margin-inline-end: auto;
    font-weight: 600;
  }

  .btn-link {
    border: none;
    background: transparent;
    padding: 2px 4px;
    font-size: 0.76rem;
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

  .edit-form {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .edit-field {
    display: flex;
    flex-direction: column;
    gap: 3px;
  }

  .edit-label {
    font-size: 0.72rem;
    font-weight: 600;
    color: var(--muted);
  }

  .edit-input,
  .edit-textarea {
    width: 100%;
    padding: 5px 8px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    font-size: 0.84rem;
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
    padding: 4px 10px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--surface-muted);
    font-size: 0.76rem;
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

  .btn-sm:disabled {
    opacity: 0.6;
    cursor: not-allowed;
  }
</style>
