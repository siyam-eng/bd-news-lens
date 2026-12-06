<script lang="ts">
  import { onMount, tick } from "svelte";
  import { getEditorialSession } from "../../lib/editorialSession";
  import type {
    BcsThemeMeta,
    EditorialArticleDetail,
    EditorialScope,
    EditorialVisibility,
    ImportUrlPreview,
  } from "../../lib/editorialTypes";

  interface Props {
    open: boolean;
    themes: BcsThemeMeta[];
    isAdmin?: boolean;
    onClose: () => void;
    onSaved: (article: EditorialArticleDetail) => void;
  }

  let { open, themes, isAdmin = true, onClose, onSaved }: Props = $props();

  let dialogEl: HTMLDialogElement | undefined = $state();
  let pasteTitleEl: HTMLInputElement | undefined = $state();
  let importUrlEl: HTMLInputElement | undefined = $state();

  let activeTab: "paste" | "url" = $state("paste");

  // Paste Text state
  let pasteTitle = $state("");
  let pasteSourceName = $state("");
  let pasteScope: EditorialScope = $state("bangladesh");
  let pasteUrl = $state("");
  let pasteAuthor = $state("");
  let pasteThemes: string[] = $state([]);
  let pasteBody = $state("");
  let pasteVisibility: EditorialVisibility = $state("shared");

  // Import URL state
  let urlInput = $state("");
  let preview: ImportUrlPreview | null = $state(null);
  let previewTitle = $state("");
  let previewSourceName = $state("");
  let previewScope: EditorialScope = $state("bangladesh");
  let previewAuthor = $state("");
  let previewThemes: string[] = $state([]);
  let previewBody = $state("");
  let previewVisibility: EditorialVisibility = $state("shared");

  let fetchingPreview = $state(false);
  let saving = $state(false);
  let errorMsg: string | null = $state(null);

  let modalSessionSeq = 0;
  let prevOpen = false;

  function resetState() {
    modalSessionSeq += 1;
    activeTab = "paste";
    pasteTitle = "";
    pasteSourceName = "";
    pasteScope = "bangladesh";
    pasteUrl = "";
    pasteAuthor = "";
    pasteThemes = [];
    pasteBody = "";
    pasteVisibility = isAdmin ? "shared" : "personal";

    urlInput = "";
    preview = null;
    previewTitle = "";
    previewSourceName = "";
    previewScope = "bangladesh";
    previewAuthor = "";
    previewThemes = [];
    previewBody = "";
    previewVisibility = isAdmin ? "shared" : "personal";

    fetchingPreview = false;
    saving = false;
    errorMsg = null;
  }

  $effect(() => {
    if (open !== prevOpen) {
      prevOpen = open;
      if (!open) {
        modalSessionSeq += 1;
        fetchingPreview = false;
        saving = false;
      }
    }
    if (!dialogEl) return;
    if (open && !dialogEl.open) {
      resetState();
      if (typeof dialogEl.showModal === "function") {
        dialogEl.showModal();
      } else {
        dialogEl.setAttribute("open", "");
      }
      void tick().then(() => {
        pasteTitleEl?.focus();
      });
    } else if (!open && dialogEl.open) {
      if (typeof dialogEl.close === "function") {
        dialogEl.close();
      } else {
        dialogEl.removeAttribute("open");
      }
    }
  });

  onMount(() => {
    const el = dialogEl;
    if (!el || "closedBy" in HTMLDialogElement.prototype) return;

    const outside = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      return (
        e.clientX < r.left ||
        e.clientX > r.right ||
        e.clientY < r.top ||
        e.clientY > r.bottom
      );
    };

    let pressedOutside = false;
    const onDown = (e: PointerEvent) => {
      pressedOutside = outside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && outside(e)) {
        el.close?.();
      }
    };

    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointerup", onUp);
    return () => {
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointerup", onUp);
    };
  });

  function handleDialogClose() {
    modalSessionSeq += 1;
    fetchingPreview = false;
    saving = false;
    if (open) {
      onClose();
    }
  }

  function switchTab(tab: "paste" | "url") {
    activeTab = tab;
    errorMsg = null;
    void tick().then(() => {
      if (tab === "paste") {
        pasteTitleEl?.focus();
      } else {
        importUrlEl?.focus();
      }
    });
  }

  function toggleTheme(list: string[], id: string): string[] {
    return list.includes(id) ? list.filter((item) => item !== id) : [...list, id];
  }

  async function handlePasteSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (!open || saving) return;

    const title = pasteTitle.trim();
    const sourceName = pasteSourceName.trim();
    const bodyText = pasteBody.trim();
    if (!title || !sourceName || !bodyText) {
      errorMsg = "Title, source name, and editorial body are required.";
      return;
    }

    const seq = modalSessionSeq;
    saving = true;
    errorMsg = null;
    try {
      const saved = await getEditorialSession().createManualEditorial({
        title,
        source_name: sourceName,
        scope: pasteScope,
        url: pasteUrl.trim() || null,
        author: pasteAuthor.trim() || null,
        body_text: bodyText,
        themes: pasteThemes,
        visibility: isAdmin ? pasteVisibility : "personal",
      });
      if (seq !== modalSessionSeq || !open) return;
      onSaved(saved);
      if (open) onClose();
    } catch (err) {
      if (seq !== modalSessionSeq || !open) return;
      errorMsg = err instanceof Error ? err.message : "Failed to save editorial";
    } finally {
      if (seq === modalSessionSeq) {
        saving = false;
      }
    }
  }

  async function handleFetchPreview(e: SubmitEvent) {
    e.preventDefault();
    if (!open || fetchingPreview || saving) return;

    const targetUrl = urlInput.trim();
    if (!targetUrl) {
      errorMsg = "Enter an editorial URL to fetch.";
      return;
    }

    const seq = modalSessionSeq;
    fetchingPreview = true;
    errorMsg = null;
    try {
      const result = await getEditorialSession().importEditorialUrl({ url: targetUrl, save: false });
      if (seq !== modalSessionSeq || !open) return;
      preview = result;
      previewTitle = result.title;
      previewSourceName = result.source_name;
      previewScope = result.scope;
      previewAuthor = result.author ?? "";
      previewThemes = [...result.themes];
      previewBody = result.paragraphs.join("\n\n");
    } catch (err) {
      if (seq !== modalSessionSeq || !open) return;
      errorMsg = err instanceof Error ? err.message : "Failed to extract editorial from URL";
    } finally {
      if (seq === modalSessionSeq) {
        fetchingPreview = false;
      }
    }
  }

  async function handleSavePreview(e: SubmitEvent) {
    e.preventDefault();
    if (!open || !preview || saving) return;

    const title = previewTitle.trim();
    const sourceName = previewSourceName.trim();
    const bodyText = previewBody.trim();
    if (!title || !sourceName || !bodyText) {
      errorMsg = "Title, source name, and extracted body are required.";
      return;
    }

    const seq = modalSessionSeq;
    saving = true;
    errorMsg = null;
    try {
      const origBody = preview.paragraphs.join("\n\n").trim();
      const bodyOrMetaEdited =
        title !== preview.title.trim() ||
        (previewAuthor.trim() || null) !== (preview.author?.trim() || null) ||
        bodyText !== origBody;

      const session = getEditorialSession();
      const saved = bodyOrMetaEdited
        ? await session.createManualEditorial({
            title,
            source_name: sourceName,
            scope: previewScope,
            language: preview.language,
            url: preview.url,
            author: previewAuthor.trim() || null,
            published_at: preview.published_at,
            body_text: bodyText,
            themes: previewThemes,
            visibility: isAdmin ? previewVisibility : "personal",
          })
        : await session.importEditorialUrl({
            url: preview.url,
            scope: previewScope,
            source_name: sourceName,
            themes: previewThemes,
            save: true,
            visibility: isAdmin ? previewVisibility : "personal",
          });

      if (seq !== modalSessionSeq || !open) return;
      onSaved(saved);
      if (open) onClose();
    } catch (err) {
      if (seq !== modalSessionSeq || !open) return;
      errorMsg = err instanceof Error ? err.message : "Failed to save imported editorial";
    } finally {
      if (seq === modalSessionSeq) {
        saving = false;
      }
    }
  }
</script>

<dialog
  bind:this={dialogEl}
  closedby="any"
  aria-labelledby="import-editorial-title"
  onclose={handleDialogClose}
>
  <div class="modal-head">
    <h1 id="import-editorial-title">Add Editorial to Reading Desk</h1>
    <form method="dialog">
      <button type="submit" class="close-btn">Close</button>
    </form>
  </div>

  <div class="tab-bar" role="tablist" aria-label="Editorial import method">
    <button
      type="button"
      role="tab"
      class="tab-btn"
      class:active={activeTab === "paste"}
      aria-selected={activeTab === "paste"}
      onclick={() => switchTab("paste")}
    >
      Paste Text
    </button>
    <button
      type="button"
      role="tab"
      class="tab-btn"
      class:active={activeTab === "url"}
      aria-selected={activeTab === "url"}
      onclick={() => switchTab("url")}
    >
      Import URL
    </button>
  </div>

  <div class="modal-body">
    {#if errorMsg}
      <p class="error-banner" role="alert">{errorMsg}</p>
    {/if}

    {#if activeTab === "paste"}
      <form class="form-stack" onsubmit={handlePasteSubmit}>
        <label class="field">
          <span class="field-label">Title *</span>
          <!-- svelte-ignore a11y_autofocus -->
          <input
            bind:this={pasteTitleEl}
            type="text"
            class="field-input"
            bind:value={pasteTitle}
            placeholder="e.g. Reforming Bangladesh's Banking Governance"
            required
            autofocus
          />
        </label>

        <div class="two-col">
          <label class="field">
            <span class="field-label">Source Name *</span>
            <input
              type="text"
              class="field-input"
              bind:value={pasteSourceName}
              placeholder="e.g. The Daily Star / Prothom Alo"
              required
            />
          </label>

          <label class="field">
            <span class="field-label">Scope</span>
            <select class="field-input" bind:value={pasteScope}>
              <option value="bangladesh">Bangladesh</option>
              <option value="international">International</option>
            </select>
          </label>
        </div>

        <div class="two-col">
          <label class="field">
            <span class="field-label">Original URL (optional)</span>
            <input
              type="url"
              class="field-input"
              bind:value={pasteUrl}
              placeholder="https://..."
            />
          </label>

          <label class="field">
            <span class="field-label">Author (optional)</span>
            <input
              type="text"
              class="field-input"
              bind:value={pasteAuthor}
              placeholder="Columnist or editorial board"
            />
          </label>
        </div>

        {#if themes.length > 0}
          <div class="field">
            <span class="field-label">BCS Essay Themes</span>
            <div class="theme-chips">
              {#each themes as theme (theme.id)}
                {@const active = pasteThemes.includes(theme.id)}
                <button
                  type="button"
                  class="theme-chip"
                  class:active
                  aria-pressed={active}
                  style:--chip-color={theme.color}
                  onclick={() => (pasteThemes = toggleTheme(pasteThemes, theme.id))}
                >
                  {theme.label}
                </button>
              {/each}
            </div>
          </div>
        {/if}

        <label class="field">
          <span class="field-label">Editorial Body * (Markdown supported)</span>
          <textarea
            class="field-textarea"
            rows={8}
            bind:value={pasteBody}
            placeholder="Paste editorial text or Markdown (## Headings, **bold**, *italic*, > quotes)..."
            required
          ></textarea>
        </label>

        {#if isAdmin}
          <label class="field">
            <span class="field-label">Visibility</span>
            <select class="field-input" bind:value={pasteVisibility}>
              <option value="shared">Shared (public feed)</option>
              <option value="personal">Personal (only visible to me)</option>
            </select>
          </label>
        {:else}
          <p class="visibility-hint">
            Saved to your <strong>Personal Editorials</strong> (private to you).
          </p>
        {/if}

        <div class="modal-actions">
          <button type="button" class="btn-secondary" onclick={onClose} disabled={saving}>
            Cancel
          </button>
          <button type="submit" class="btn-primary" disabled={saving}>
            {saving ? "Saving..." : "Save Editorial"}
          </button>
        </div>
      </form>
    {:else}
      <form class="url-fetch-form" onsubmit={handleFetchPreview}>
        <label class="field url-field">
          <span class="field-label">Editorial Article URL *</span>
          <!-- svelte-ignore a11y_autofocus -->
          <input
            bind:this={importUrlEl}
            type="url"
            class="field-input"
            bind:value={urlInput}
            placeholder="https://www.thedailystar.net/opinion/..."
            required
            autofocus
          />
        </label>
        <button type="submit" class="btn-primary fetch-btn" disabled={fetchingPreview || saving}>
          {fetchingPreview ? "Fetching..." : "Fetch & Preview"}
        </button>
      </form>

      {#if preview}
        <form class="form-stack preview-form" onsubmit={handleSavePreview}>
          <div class="preview-meta">
            <span>Extracted: {preview.word_count} words · ~{preview.reading_time_min} min read</span>
            <span>Language: {preview.language.toUpperCase()}</span>
          </div>

          <label class="field">
            <span class="field-label">Title *</span>
            <input type="text" class="field-input" bind:value={previewTitle} required />
          </label>

          <div class="two-col">
            <label class="field">
              <span class="field-label">Source Name *</span>
              <input type="text" class="field-input" bind:value={previewSourceName} required />
            </label>

            <label class="field">
              <span class="field-label">Scope</span>
              <select class="field-input" bind:value={previewScope}>
                <option value="bangladesh">Bangladesh</option>
                <option value="international">International</option>
              </select>
            </label>
          </div>

          <label class="field">
            <span class="field-label">Author (optional)</span>
            <input type="text" class="field-input" bind:value={previewAuthor} />
          </label>

          {#if themes.length > 0}
            <div class="field">
              <span class="field-label">BCS Essay Themes</span>
              <div class="theme-chips">
                {#each themes as theme (theme.id)}
                  {@const active = previewThemes.includes(theme.id)}
                  <button
                    type="button"
                    class="theme-chip"
                    class:active
                    aria-pressed={active}
                    style:--chip-color={theme.color}
                    onclick={() => (previewThemes = toggleTheme(previewThemes, theme.id))}
                  >
                    {theme.label}
                  </button>
                {/each}
              </div>
            </div>
          {/if}

          <label class="field">
            <span class="field-label">Extracted Text (editable) *</span>
            <textarea class="field-textarea" rows={7} bind:value={previewBody} required></textarea>
          </label>

          {#if isAdmin}
            <label class="field">
              <span class="field-label">Visibility</span>
              <select class="field-input" bind:value={previewVisibility}>
                <option value="shared">Shared (public feed)</option>
                <option value="personal">Personal (only visible to me)</option>
              </select>
            </label>
          {:else}
            <p class="visibility-hint">
              Saved to your <strong>Personal Editorials</strong> (private to you).
            </p>
          {/if}

          <div class="modal-actions">
            <button type="button" class="btn-secondary" onclick={onClose} disabled={saving}>
              Cancel
            </button>
            <button type="submit" class="btn-primary" disabled={saving}>
              {saving ? "Saving..." : "Save to Desk"}
            </button>
          </div>
        </form>
      {/if}
    {/if}
  </div>
</dialog>

<style>
  .modal-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 16px 20px;
    border-bottom: 1px solid var(--border);
  }

  .modal-head h1 {
    margin: 0;
    font-size: 1.15rem;
    font-family: var(--font-serif);
  }

  .close-btn {
    padding: 5px 12px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface-muted);
    cursor: pointer;
    font-size: 0.85rem;
  }

  .tab-bar {
    display: flex;
    gap: 6px;
    padding: 10px 20px 0;
    border-bottom: 1px solid var(--border);
  }

  .tab-btn {
    border: 1px solid transparent;
    border-bottom: none;
    background: transparent;
    padding: 7px 14px;
    border-radius: 7px 7px 0 0;
    font-size: 0.88rem;
    font-weight: 600;
    color: var(--muted);
    cursor: pointer;
  }

  .tab-btn.active {
    background: var(--bg);
    color: var(--ink);
    border-color: var(--border);
    margin-bottom: -1px;
    padding-bottom: 8px;
  }

  .modal-body {
    padding: 16px 20px 20px;
    overflow: auto;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .error-banner {
    margin: 0;
    padding: 8px 12px;
    border-radius: 7px;
    font-size: 0.85rem;
    color: var(--crimson);
    background: var(--crimson-soft);
  }

  .form-stack {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  .two-col {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }

  @media (max-width: 600px) {
    .two-col {
      grid-template-columns: 1fr;
    }
  }

  .field {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .field-label {
    font-size: 0.78rem;
    font-weight: 600;
    color: var(--muted);
  }

  .field-input,
  .field-textarea {
    width: 100%;
    padding: 7px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    font-size: 0.9rem;
  }

  .field-textarea {
    resize: vertical;
    line-height: 1.5;
  }

  .theme-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .theme-chip {
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 0.78rem;
    font-weight: 600;
    background: var(--surface-muted);
    cursor: pointer;
  }

  .theme-chip.active {
    background: var(--brand-soft);
    border-color: var(--chip-color, var(--brand));
    color: var(--ink);
  }

  .url-fetch-form {
    display: flex;
    align-items: flex-end;
    gap: 10px;
  }

  .url-field {
    flex: 1;
  }

  .fetch-btn {
    white-space: nowrap;
    height: 36px;
  }

  .preview-form {
    border-top: 1px solid var(--border);
    padding-top: 12px;
  }

  .preview-meta {
    display: flex;
    justify-content: space-between;
    font-size: 0.78rem;
    color: var(--muted);
    background: var(--surface-muted);
    padding: 6px 10px;
    border-radius: 6px;
  }

  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    padding-top: 4px;
  }

  .btn-secondary,
  .btn-primary {
    padding: 7px 14px;
    border-radius: 6px;
    font-size: 0.86rem;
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

  .btn-primary:disabled,
  .btn-secondary:disabled {
    opacity: 0.6;
    cursor: not-allowed;
  }
  .visibility-hint {
    margin: 0;
    padding: 8px 10px;
    border-radius: 6px;
    background: var(--brand-soft);
    color: var(--ink);
    font-size: 0.84rem;
  }
</style>
