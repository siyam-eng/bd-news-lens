<script lang="ts">
  import { tick } from "svelte";
  import {
    NOTE_TYPE_META,
    NOTE_TYPE_ORDER,
    type AnchorRect,
    type BcsThemeMeta,
    type NoteType,
  } from "../../lib/editorialTypes";

  interface Props {
    open: boolean;
    anchorRect: AnchorRect | null;
    quoteText: string;
    mode: "word" | "sentence" | "paragraph" | "range";
    canToggleWordSentence: boolean;
    initialNoteType: NoteType;
    initialThemeId: string | null;
    themes: BcsThemeMeta[];
    saving?: boolean;
    error: string | null;
    infoNotice?: string | null;
    onSwitchScope: (scope: "word" | "sentence" | "paragraph") => void;
    onSave: (payload: {
      note_type: NoteType;
      theme_id: string | null;
      note_body: string;
    }) => void;
    onClose: () => void;
  }

  let {
    open,
    anchorRect,
    quoteText,
    mode,
    canToggleWordSentence,
    initialNoteType,
    initialThemeId,
    themes,
    saving = false,
    error,
    infoNotice = null,
    onSwitchScope,
    onSave,
    onClose,
  }: Props = $props();

  let noteType: NoteType = $state("note");
  let themeId: string = $state("");
  let noteBody: string = $state("");
  let userPickedType = $state(false);

  let popoverEl: HTMLDivElement | undefined = $state();
  let textareaEl: HTMLTextAreaElement | undefined = $state();
  let posTop = $state(80);
  let posLeft = $state(16);

  let wasOpen = false;

  function isCoarsePointer(): boolean {
    return (
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(pointer: coarse)").matches
    );
  }

  $effect(() => {
    if (open && !wasOpen) {
      noteType = initialNoteType;
      themeId = initialThemeId ?? "";
      noteBody = "";
      userPickedType = false;
      if (!isCoarsePointer()) {
        void tick().then(() => {
          textareaEl?.focus();
        });
      }
    } else if (open && !userPickedType) {
      noteType = initialNoteType;
    }
    wasOpen = open;
  });

  function updatePosition() {
    if (!open || typeof window === "undefined") return;
    const vw = window.innerWidth || 1024;
    const vh = window.innerHeight || 768;
    const margin = 12;
    const width = Math.min(368, vw - margin * 2);
    const height = popoverEl?.offsetHeight || 340;

    if (!anchorRect) {
      posLeft = Math.max(margin, Math.round((vw - width) / 2));
      posTop = Math.max(margin, Math.min(vh - height - margin, 96));
      return;
    }

    const desiredLeft = anchorRect.left + anchorRect.width / 2 - width / 2;
    posLeft = Math.max(margin, Math.min(vw - width - margin, Math.round(desiredLeft)));

    const spaceBelow = vh - anchorRect.bottom - margin;
    const spaceAbove = anchorRect.top - margin;
    if (spaceBelow >= height + 8 || spaceBelow >= spaceAbove) {
      posTop = Math.max(margin, Math.min(vh - height - margin, Math.round(anchorRect.bottom + 8)));
    } else {
      posTop = Math.max(margin, Math.round(anchorRect.top - height - 8));
    }
  }

  $effect(() => {
    if (!open) return;
    // Track dependencies so position recomputes when anchor, mode, quote, or error changes.
    void anchorRect;
    void quoteText;
    void mode;
    void error;
    void tick().then(() => updatePosition());
  });

  function handleWindowKeydown(e: KeyboardEvent) {
    if (!open) return;
    if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    }
  }

  function handleTextareaKeydown(e: KeyboardEvent) {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      submitAnnotation();
    }
  }

  function selectNoteType(id: NoteType) {
    noteType = id;
    userPickedType = true;
  }

  function submitAnnotation() {
    if (saving) return;
    onSave({
      note_type: noteType,
      theme_id: themeId ? themeId : null,
      note_body: noteBody.trim(),
    });
  }

  function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    submitAnnotation();
  }

  let selectedMeta = $derived(NOTE_TYPE_META[noteType]);
</script>

<svelte:window onkeydown={handleWindowKeydown} onresize={updatePosition} />

{#if open}
  <div class="popover-backdrop" aria-hidden="true" onclick={onClose}></div>
  <div
    bind:this={popoverEl}
    class="annotation-popover"
    style:top="{posTop}px"
    style:left="{posLeft}px"
    aria-label="Create editorial annotation"
  >
    <div class="popover-head">
      <div class="head-left">
        <span class="mode-badge">
          {mode === "word"
            ? "Word"
            : mode === "sentence"
              ? "Sentence"
              : mode === "paragraph"
                ? "Paragraph"
                : "Selection"}
        </span>
        {#if canToggleWordSentence}
          <div class="scope-switch" role="group" aria-label="Selection granularity">
            <button
              type="button"
              class="scope-btn"
              class:active={mode === "word"}
              aria-pressed={mode === "word"}
              onclick={() => onSwitchScope("word")}
            >
              Word
            </button>
            <button
              type="button"
              class="scope-btn"
              class:active={mode === "sentence"}
              aria-pressed={mode === "sentence"}
              onclick={() => onSwitchScope("sentence")}
            >
              Sentence
            </button>
            <button
              type="button"
              class="scope-btn"
              class:active={mode === "paragraph"}
              aria-pressed={mode === "paragraph"}
              onclick={() => onSwitchScope("paragraph")}
            >
              Paragraph
            </button>
          </div>
        {/if}
      </div>

      <button
        type="button"
        class="close-btn"
        onclick={onClose}
        aria-label="Close annotation composer"
      >
        ×
      </button>
    </div>

    <blockquote class="quote-preview {selectedMeta.cssClass}">
      {quoteText}
    </blockquote>

    {#if infoNotice}
      <p class="info-notice">{infoNotice}</p>
    {/if}

    <form class="popover-form" onsubmit={handleSubmit}>
      <div class="field-label">Highlight type</div>
      <div class="type-pills" role="group" aria-label="Highlight type">
        {#each NOTE_TYPE_ORDER as id (id)}
          {@const meta = NOTE_TYPE_META[id]}
          <button
            type="button"
            class="type-pill {meta.cssClass}"
            class:selected={noteType === id}
            aria-pressed={noteType === id}
            title={meta.description}
            onclick={() => selectNoteType(id)}
          >
            {meta.shortLabel}
          </button>
        {/each}
      </div>

      {#if themes.length > 0}
        <label class="field-block">
          <span class="field-label">Theme (optional)</span>
          <select class="field-select" bind:value={themeId}>
            <option value="">None / General</option>
            {#each themes as theme (theme.id)}
              <option value={theme.id}>{theme.label}</option>
            {/each}
          </select>
        </label>
      {/if}

      <label class="field-block">
        <span class="field-label">Note (optional for highlight-only)</span>
        <textarea
          bind:this={textareaEl}
          bind:value={noteBody}
          rows={3}
          class="field-textarea"
          placeholder="Meaning, context, data takeaway, or essay angle..."
          onkeydown={handleTextareaKeydown}
        ></textarea>
      </label>

      {#if error}
        <p class="error-msg" role="alert">{error}</p>
      {/if}

      <div class="popover-actions">
        <span class="shortcut-hint">Ctrl/⌘ + Enter</span>
        <div class="action-buttons">
          <button type="button" class="btn-secondary" onclick={onClose} disabled={saving}>
            Cancel
          </button>
          <button type="submit" class="btn-primary" disabled={saving}>
            {#if saving}
              Saving...
            {:else if noteBody.trim().length === 0}
              Save Highlight
            {:else}
              Save Note
            {/if}
          </button>
        </div>
      </div>
    </form>
  </div>
{/if}

<style>
  .popover-backdrop {
    display: none;
  }

  .annotation-popover {
    position: fixed;
    z-index: 60;
    width: min(368px, calc(100vw - 24px));
    background: var(--surface);
    color: var(--ink);
    border: 1px solid var(--border);
    border-radius: 10px;
    box-shadow: 0 14px 36px rgba(15, 20, 18, 0.22);
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .popover-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }

  .head-left {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .mode-badge {
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--muted);
  }

  .scope-switch {
    display: inline-flex;
    border: 1px solid var(--border);
    border-radius: 6px;
    overflow: hidden;
    background: var(--surface-muted);
  }

  .scope-btn {
    border: none;
    background: transparent;
    padding: 2px 8px;
    font-size: 0.76rem;
    font-weight: 600;
    cursor: pointer;
    color: var(--muted);
  }

  .scope-btn.active {
    background: var(--brand);
    color: #ffffff;
  }

  .close-btn {
    border: 1px solid var(--border);
    background: var(--surface-muted);
    border-radius: 6px;
    width: 26px;
    height: 26px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    font-size: 1rem;
    line-height: 1;
  }

  .quote-preview {
    margin: 0;
    padding: 6px 10px;
    border-radius: 6px;
    font-family: var(--font-serif);
    font-size: 0.9rem;
    line-height: 1.45;
    max-height: 4.5em;
    overflow-y: auto;
    border-inline-start: 3px solid var(--brand);
    background: var(--surface-muted);
  }

  .quote-preview.hl-data_stat {
    background: var(--hl-data-bg);
    border-inline-start-color: var(--hl-data-line);
  }

  .quote-preview.hl-policy_concept {
    background: var(--hl-policy-bg);
    border-inline-start-color: var(--hl-policy-line);
  }

  .quote-preview.hl-argument_quote {
    background: var(--hl-arg-bg);
    border-inline-start-color: var(--hl-arg-line);
  }

  .quote-preview.hl-vocabulary {
    background: var(--hl-vocab-bg);
    border-inline-start-color: var(--hl-vocab-line);
  }

  .quote-preview.hl-note {
    background: var(--hl-note-bg);
    border-inline-start-color: var(--hl-note-line);
  }

  .popover-form {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .field-block {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .field-label {
    font-size: 0.74rem;
    font-weight: 600;
    color: var(--muted);
  }

  .type-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }

  .type-pill {
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 3px 9px;
    font-size: 0.75rem;
    font-weight: 600;
    background: var(--surface-muted);
    cursor: pointer;
  }

  .type-pill.selected.hl-data_stat {
    background: var(--hl-data-bg);
    border-color: var(--hl-data-line);
  }

  .type-pill.selected.hl-policy_concept {
    background: var(--hl-policy-bg);
    border-color: var(--hl-policy-line);
  }

  .type-pill.selected.hl-argument_quote {
    background: var(--hl-arg-bg);
    border-color: var(--hl-arg-line);
  }

  .type-pill.selected.hl-vocabulary {
    background: var(--hl-vocab-bg);
    border-color: var(--hl-vocab-line);
  }

  .type-pill.selected.hl-note {
    background: var(--hl-note-bg);
    border-color: var(--hl-note-line);
  }

  .field-select,
  .field-textarea {
    width: 100%;
    padding: 6px 9px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    font-size: 0.85rem;
  }

  .field-textarea {
    resize: vertical;
    min-height: 64px;
    line-height: 1.45;
  }

  .error-msg {
    margin: 0;
    font-size: 0.8rem;
    color: var(--crimson);
    background: var(--crimson-soft);
    padding: 5px 8px;
    border-radius: 6px;
  }

  .popover-actions {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-top: 2px;
  }

  .shortcut-hint {
    font-size: 0.72rem;
    color: var(--muted);
  }

  .action-buttons {
    display: flex;
    gap: 6px;
  }

  .btn-secondary,
  .btn-primary {
    padding: 6px 12px;
    border-radius: 6px;
    font-size: 0.82rem;
    font-weight: 600;
    cursor: pointer;
  }

  .btn-secondary {
    border: 1px solid var(--border);
    background: var(--surface-muted);
  }

  .btn-primary {
    border: 1px solid var(--brand);
    background: var(--brand);
    color: #ffffff;
  }

  .info-notice {
    margin: 0;
    font-size: 0.76rem;
    color: var(--muted);
    background: var(--surface-muted);
    border: 1px solid var(--border);
    padding: 5px 8px;
    border-radius: 6px;
  }

  .btn-primary:disabled,
  .btn-secondary:disabled {
    opacity: 0.6;
    cursor: not-allowed;
  }

  @media (pointer: coarse) {
    .shortcut-hint {
      display: none;
    }
  }

  @media (max-width: 640px) {
    .popover-backdrop {
      display: block;
      position: fixed;
      inset: 0;
      z-index: 59;
      background: rgba(15, 20, 18, 0.36);
    }

    .annotation-popover {
      left: 8px !important;
      right: 8px;
      bottom: max(8px, env(safe-area-inset-bottom));
      top: auto !important;
      width: auto;
      max-height: min(78dvh, 520px);
      overflow-y: auto;
      border-radius: 14px;
      padding: 14px;
    }

    .scope-btn {
      min-height: 36px;
      padding: 6px 10px;
      font-size: 0.8rem;
    }

    .close-btn {
      width: 36px;
      height: 36px;
      font-size: 1.15rem;
    }

    .type-pill {
      min-height: 36px;
      padding: 6px 11px;
      font-size: 0.8rem;
    }

    .btn-secondary,
    .btn-primary {
      min-height: 40px;
      padding: 8px 14px;
      font-size: 0.86rem;
    }

    .shortcut-hint {
      display: none;
    }

    .popover-actions {
      justify-content: flex-end;
    }
  }
</style>
