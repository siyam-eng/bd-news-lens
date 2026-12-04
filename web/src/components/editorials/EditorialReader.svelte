<script lang="ts">
  import { onDestroy, onMount, tick } from "svelte";
  import {
    findSentenceBounds,
    findWordBounds,
    resolveParagraphOffset,
  } from "../../lib/annotations";
  import {
    parseMarkdownBlock,
    segmentFormattedParagraph,
    type FormattedParagraphSegment,
  } from "../../lib/markdown";
  import {
    createAnnotation,
    deleteAnnotation,
    deleteEditorial,
    updateAnnotation,
    updateEditorial,
  } from "../../lib/editorialApi";
  import {
    fetchMetaCached,
    getCachedArticle,
    getCachedMeta,
    getEditorialCached,
    invalidateNotebookCaches,
    patchCachedArticleSummary,
    reanchorAnnotationsLocally,
    removeCachedArticleEverywhere,
    setCachedArticle,
  } from "../../lib/editorialCache";
  import {
    ANALYTICAL_MODE_META,
    AUTHOR_TYPE_META,
    BCS_PAPER_META,
    PRIORITY_TIER_META,
    type AnchorRect,
    type BcsThemeMeta,
    type EditorialAnnotation,
    type EditorialArticleDetail,
    type NoteType,
    type PriorityTier,
    type UpdateAnnotationInput,
  } from "../../lib/editorialTypes";
  import AnnotationPopover from "./AnnotationPopover.svelte";
  import NotesSidebar from "./NotesSidebar.svelte";

  interface Props {
    articleId: string;
    focusAnnotationId?: string | null;
    onBack: () => void;
    onDeleted?: () => void;
  }

  let { articleId, focusAnnotationId = null, onBack, onDeleted }: Props = $props();

  interface PendingDraft {
    paragraphIndex: number;
    startOffset: number;
    endOffset: number;
    quoteText: string;
    caretOffset: number;
    mode: "word" | "sentence" | "range";
    canToggleWordSentence: boolean;
    initialNoteType: NoteType;
    anchorRect: AnchorRect | null;
  }

  const HINT_STORAGE_KEY = "bdnews-reader-hint-dismissed";
  const FONT_STORAGE_KEY = "bdnews-reader-font";
  const FONT_SIZE_STORAGE_KEY = "bdnews-reader-font-size";

  function readHintDismissed(): boolean {
    try {
      return localStorage.getItem(HINT_STORAGE_KEY) === "1";
    } catch {
      return false;
    }
  }

  function readSavedReaderFont(): "serif" | "sans" {
    try {
      return localStorage.getItem(FONT_STORAGE_KEY) === "sans" ? "sans" : "serif";
    } catch {
      return "serif";
    }
  }

  function readSavedFontSize(): number {
    try {
      const raw = localStorage.getItem(FONT_SIZE_STORAGE_KEY);
      if (!raw) return 1.15;
      const parsed = Number(raw);
      if (!Number.isFinite(parsed)) return 1.15;
      return Math.max(0.95, Math.min(1.45, parsed));
    } catch {
      return 1.15;
    }
  }

  let article: EditorialArticleDetail | null = $state(null);
  let themes: BcsThemeMeta[] = $state([]);
  let loading = $state(true);
  let error: string | null = $state(null);
  let actionError: string | null = $state(null);

  let fontSizeRem = $state(readSavedFontSize());
  let readerFont: "serif" | "sans" = $state(readSavedReaderFont());
  let hintDismissed = $state(readHintDismissed());
  let editingThemes = $state(false);
  let editingMarkdown = $state(false);
  let editorTab: "write" | "preview" = $state("write");
  let editTitle = $state("");
  let editBody = $state("");
  let savingMarkdown = $state(false);
  let editTextareaEl: HTMLTextAreaElement | undefined = $state();
  let confirmingDeleteArticle = $state(false);
  let busyToolbar = $state(false);
  let pendingSyncCount = $state(0);
  let justSynced = $state(false);

  let activeAnnotationId: string | null = $state(null);
  let pulsingAnnotationId: string | null = $state(null);

  let draft: PendingDraft | null = $state(null);
  let savingAnnotation = $state(false);
  let popoverError: string | null = $state(null);

  let readerCanvasEl: HTMLElement | undefined = $state();
  let pulseTimer: ReturnType<typeof setTimeout> | null = null;
  let syncSavedTimer: ReturnType<typeof setTimeout> | null = null;
  let selectionTimer: ReturnType<typeof setTimeout> | null = null;
  let scrollSaveTimer: ReturnType<typeof setTimeout> | null = null;
  let justHandledSelection = false;
  let loadSeq = 0;
  let readRev = 0;
  let bookmarkRev = 0;
  let themesRev = 0;

  const pendingCreates = new Map<string, Promise<EditorialAnnotation>>();
  const tempToRealId = new Map<string, string>();
  const cancelledTempIds = new Set<string>();
  const pendingTempEdits = new Map<string, UpdateAnnotationInput>();

  function beginSync() {
    if (syncSavedTimer !== null) {
      clearTimeout(syncSavedTimer);
      syncSavedTimer = null;
    }
    justSynced = false;
    pendingSyncCount += 1;
  }

  function endSync() {
    pendingSyncCount = Math.max(0, pendingSyncCount - 1);
    if (pendingSyncCount === 0) {
      justSynced = true;
      if (syncSavedTimer !== null) clearTimeout(syncSavedTimer);
      syncSavedTimer = setTimeout(() => {
        justSynced = false;
      }, 1500);
    }
  }

  let themeMap = $derived(new Map(themes.map((t) => [t.id, t])));

  let annotationsByParagraph = $derived.by(() => {
    const grouped = new Map<number, EditorialAnnotation[]>();
    if (!article) return grouped;
    for (const ann of article.annotations) {
      const list = grouped.get(ann.paragraph_index) ?? [];
      list.push(ann);
      grouped.set(ann.paragraph_index, list);
    }
    return grouped;
  });

  function clearPulseTimer() {
    if (pulseTimer !== null) {
      clearTimeout(pulseTimer);
      pulseTimer = null;
    }
  }

  function clearSelectionTimer() {
    if (selectionTimer !== null) {
      clearTimeout(selectionTimer);
      selectionTimer = null;
    }
  }

  async function focusAndScrollToAnnotation(annId: string) {
    activeAnnotationId = annId;
    await tick();
    if (!readerCanvasEl) return;

    const marks = readerCanvasEl.querySelectorAll("mark[data-annotation-id]");
    let targetMark: HTMLElement | null = null;
    for (const el of marks) {
      if (el.getAttribute("data-annotation-id") === annId) {
        targetMark = el as HTMLElement;
        break;
      }
    }

    if (targetMark) {
      if (typeof targetMark.scrollIntoView === "function") {
        targetMark.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      pulsingAnnotationId = annId;
      clearPulseTimer();
      pulseTimer = setTimeout(() => {
        pulsingAnnotationId = null;
      }, 1600);
    }
  }

  async function restoreOrFocusAfterLoad(id: string) {
    if (focusAnnotationId) {
      await focusAndScrollToAnnotation(focusAnnotationId);
    } else {
      activeAnnotationId = null;
      await tick();
      try {
        const savedScroll = sessionStorage.getItem(`bdnews-reader-scroll:${id}`);
        if (savedScroll && typeof window.scrollTo === "function") {
          const y = Number(savedScroll);
          if (Number.isFinite(y) && y > 0) {
            window.scrollTo({ top: y });
          }
        }
      } catch {
        // Ignore storage errors.
      }
    }
  }

  async function loadReaderData(id: string) {
    const seq = ++loadSeq;
    const cached = getCachedArticle(id);
    const cachedMeta = getCachedMeta();

    error = null;
    actionError = null;
    draft = null;
    confirmingDeleteArticle = false;
    editingThemes = false;
    editingMarkdown = false;

    if (cachedMeta) {
      themes = cachedMeta.themes;
    } else {
      void fetchMetaCached()
        .then((meta) => {
          if (seq === loadSeq) {
            themes = meta.themes;
          }
        })
        .catch(() => {
          // Non-fatal: themes editor will stay hidden if meta fails.
        });
    }

    if (cached) {
      article = cached;
      loading = false;
      void restoreOrFocusAfterLoad(id);

      // Silently revalidate in background without clobbering active local edits.
      void getEditorialCached(id)
        .then((fresh) => {
          if (seq !== loadSeq || editingMarkdown || pendingSyncCount > 0) return;
          article = fresh;
        })
        .catch(() => {
          // Keep cached copy if background refresh fails.
        });
      return;
    }

    loading = true;
    try {
      const detail = await getEditorialCached(id);
      if (seq !== loadSeq) return;
      article = detail;
      loading = false;
      await restoreOrFocusAfterLoad(id);
    } catch (err) {
      if (seq !== loadSeq) return;
      error = err instanceof Error ? err.message : "Failed to load editorial";
      loading = false;
    }
  }

  $effect(() => {
    void loadReaderData(articleId);
  });

  $effect(() => {
    if (focusAnnotationId && article && article.id === articleId) {
      void focusAndScrollToAnnotation(focusAnnotationId);
    }
  });

  onMount(() => {
    const onScroll = () => {
      if (!article) return;
      const currentId = article.id;
      if (scrollSaveTimer !== null) clearTimeout(scrollSaveTimer);
      scrollSaveTimer = setTimeout(() => {
        try {
          sessionStorage.setItem(
            `bdnews-reader-scroll:${currentId}`,
            String(Math.round(window.scrollY || 0))
          );
        } catch {
          // Ignore storage errors.
        }
      }, 150);
    };
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (pendingSyncCount > 0) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("beforeunload", onBeforeUnload);
    };
  });

  onDestroy(() => {
    clearPulseTimer();
    clearSelectionTimer();
    if (syncSavedTimer !== null) clearTimeout(syncSavedTimer);
    if (scrollSaveTimer !== null) clearTimeout(scrollSaveTimer);
  });

  function dismissHint() {
    hintDismissed = true;
    try {
      localStorage.setItem(HINT_STORAGE_KEY, "1");
    } catch {
      // Ignore storage errors.
    }
  }

  function adjustFontSize(delta: number) {
    const next = Math.round((fontSizeRem + delta) * 100) / 100;
    fontSizeRem = Math.max(0.95, Math.min(1.45, next));
    try {
      localStorage.setItem(FONT_SIZE_STORAGE_KEY, String(fontSizeRem));
    } catch {
      // Ignore storage errors.
    }
  }

  function setReaderFont(next: "serif" | "sans") {
    readerFont = next;
    try {
      localStorage.setItem(FONT_STORAGE_KEY, next);
    } catch {
      // Ignore storage errors.
    }
  }

  function toggleRead() {
    if (!article) return;
    const targetId = article.id;
    const prevRead = article.is_read;
    const nextRead = !prevRead;
    const rev = ++readRev;
    actionError = null;

    article = { ...article, is_read: nextRead };
    setCachedArticle(article);
    patchCachedArticleSummary(targetId, { is_read: nextRead });
    beginSync();

    void updateEditorial(targetId, { is_read: nextRead })
      .then((updated) => {
        if (article && article.id === targetId && rev === readRev) {
          article = { ...article, is_read: updated.is_read };
          setCachedArticle(article);
        }
        patchCachedArticleSummary(targetId, { is_read: updated.is_read });
      })
      .catch((err) => {
        if (article && article.id === targetId && rev === readRev) {
          article = { ...article, is_read: prevRead };
          setCachedArticle(article);
        }
        patchCachedArticleSummary(targetId, { is_read: prevRead });
        actionError = err instanceof Error ? err.message : "Failed to update read status";
      })
      .finally(() => {
        endSync();
      });
  }

  function toggleBookmark() {
    if (!article) return;
    const targetId = article.id;
    const prevBookmarked = article.is_bookmarked;
    const nextBookmarked = !prevBookmarked;
    const rev = ++bookmarkRev;
    actionError = null;

    article = { ...article, is_bookmarked: nextBookmarked };
    setCachedArticle(article);
    patchCachedArticleSummary(targetId, { is_bookmarked: nextBookmarked });
    beginSync();

    void updateEditorial(targetId, { is_bookmarked: nextBookmarked })
      .then((updated) => {
        if (article && article.id === targetId && rev === bookmarkRev) {
          article = { ...article, is_bookmarked: updated.is_bookmarked };
          setCachedArticle(article);
        }
        patchCachedArticleSummary(targetId, { is_bookmarked: updated.is_bookmarked });
      })
      .catch((err) => {
        if (article && article.id === targetId && rev === bookmarkRev) {
          article = { ...article, is_bookmarked: prevBookmarked };
          setCachedArticle(article);
        }
        patchCachedArticleSummary(targetId, { is_bookmarked: prevBookmarked });
        actionError = err instanceof Error ? err.message : "Failed to update bookmark";
      })
      .finally(() => {
        endSync();
      });
  }

  function toggleArticleTheme(themeId: string) {
    if (!article) return;
    const targetId = article.id;
    const prevThemes = article.themes;
    const nextThemes = prevThemes.includes(themeId)
      ? prevThemes.filter((t) => t !== themeId)
      : [...prevThemes, themeId];
    const rev = ++themesRev;
    actionError = null;

    article = { ...article, themes: nextThemes };
    setCachedArticle(article);
    patchCachedArticleSummary(targetId, { themes: nextThemes });
    beginSync();

    void updateEditorial(targetId, { themes: nextThemes })
      .then((updated) => {
        if (article && article.id === targetId && rev === themesRev) {
          article = { ...article, themes: updated.themes };
          setCachedArticle(article);
        }
        patchCachedArticleSummary(targetId, { themes: updated.themes });
      })
      .catch((err) => {
        if (article && article.id === targetId && rev === themesRev) {
          article = { ...article, themes: prevThemes };
          setCachedArticle(article);
        }
        patchCachedArticleSummary(targetId, { themes: prevThemes });
        actionError = err instanceof Error ? err.message : "Failed to update themes";
      })
      .finally(() => {
        endSync();
      });
  }

  async function handleConfirmDeleteArticle() {
    if (!article || busyToolbar) return;
    const targetId = article.id;
    busyToolbar = true;
    actionError = null;
    try {
      await deleteEditorial(targetId);
      removeCachedArticleEverywhere(targetId);
      invalidateNotebookCaches();
      if (onDeleted) {
        onDeleted();
      } else {
        onBack();
      }
    } catch (err) {
      actionError = err instanceof Error ? err.message : "Failed to delete editorial";
      busyToolbar = false;
    }
  }

  function toAnchorRect(rect: DOMRect | undefined | null, fallbackEl?: HTMLElement): AnchorRect | null {
    const r = rect && (rect.width > 0 || rect.height > 0) ? rect : fallbackEl?.getBoundingClientRect();
    if (!r) return null;
    return {
      left: r.left,
      top: r.top,
      bottom: r.bottom,
      right: r.right,
      width: r.width,
      height: r.height,
    };
  }

  function hasNonCollapsedSelection(): boolean {
    const sel = typeof window !== "undefined" ? window.getSelection() : null;
    return Boolean(sel && !sel.isCollapsed && sel.toString().trim().length > 0);
  }

  function resolveCaretOffset(pEl: HTMLElement, e: MouseEvent): number {
    const doc = document as Document & {
      caretPositionFromPoint?: (x: number, y: number) => { offsetNode: Node; offset: number } | null;
      caretRangeFromPoint?: (x: number, y: number) => Range | null;
    };

    if (typeof doc.caretPositionFromPoint === "function") {
      const pos = doc.caretPositionFromPoint(e.clientX, e.clientY);
      if (pos && pEl.contains(pos.offsetNode)) {
        const offset = resolveParagraphOffset(pEl, pos.offsetNode, pos.offset);
        if (offset !== null) return offset;
      }
    }

    if (typeof doc.caretRangeFromPoint === "function") {
      const range = doc.caretRangeFromPoint(e.clientX, e.clientY);
      if (range && pEl.contains(range.startContainer)) {
        const offset = resolveParagraphOffset(pEl, range.startContainer, range.startOffset);
        if (offset !== null) return offset;
      }
    }

    const sel = typeof window !== "undefined" ? window.getSelection() : null;
    if (sel && sel.rangeCount > 0 && sel.anchorNode && pEl.contains(sel.anchorNode)) {
      const offset = resolveParagraphOffset(pEl, sel.anchorNode, sel.anchorOffset);
      if (offset !== null) return offset;
    }

    if (e.target instanceof Node && pEl.contains(e.target)) {
      const offset = resolveParagraphOffset(pEl, e.target, 0);
      if (offset !== null) return offset;
    }

    return 0;
  }

  function openWordOrSentencePopover(
    pEl: HTMLElement,
    paragraphIndex: number,
    paraText: string,
    caretOffset: number,
    mode: "word" | "sentence",
    e: MouseEvent
  ) {
    if (!article) return;
    const bounds =
      mode === "sentence"
        ? findSentenceBounds(paraText, caretOffset, article.language)
        : findWordBounds(paraText, caretOffset, article.language);
    if (!bounds) return;

    const anchorRect = toAnchorRect(
      e.clientX || e.clientY
        ? new DOMRect(e.clientX, e.clientY, 1, 18)
        : undefined,
      pEl
    );

    popoverError = null;
    draft = {
      paragraphIndex,
      startOffset: bounds.start,
      endOffset: bounds.end,
      quoteText: bounds.text,
      caretOffset,
      mode,
      canToggleWordSentence: true,
      initialNoteType: mode === "word" ? "vocabulary" : "argument_quote",
      anchorRect,
    };
  }

  function handleParagraphMouseUp(e: MouseEvent, paragraphIndex: number, paraText: string) {
    if (e.detail >= 2) return;
    const sel = typeof window !== "undefined" ? window.getSelection() : null;
    if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return;
    if (!sel.toString().trim()) return;

    const pEl = e.currentTarget as HTMLElement;
    const range = sel.getRangeAt(0);
    if (!pEl.contains(range.startContainer) || !pEl.contains(range.endContainer)) {
      return;
    }

    const rawStart = resolveParagraphOffset(pEl, range.startContainer, range.startOffset);
    const rawEnd = resolveParagraphOffset(pEl, range.endContainer, range.endOffset);
    if (rawStart === null || rawEnd === null || rawStart === rawEnd) return;

    const lo = Math.min(rawStart, rawEnd);
    const hi = Math.max(rawStart, rawEnd);
    const slice = paraText.slice(lo, hi);
    const leading = slice.length - slice.trimStart().length;
    const trailing = slice.length - slice.trimEnd().length;
    const startOffset = lo + leading;
    const endOffset = hi - trailing;
    if (endOffset <= startOffset) return;

    justHandledSelection = true;
    clearSelectionTimer();
    selectionTimer = setTimeout(() => {
      justHandledSelection = false;
    }, 50);

    popoverError = null;
    draft = {
      paragraphIndex,
      startOffset,
      endOffset,
      quoteText: paraText.slice(startOffset, endOffset),
      caretOffset: startOffset,
      mode: "range",
      canToggleWordSentence: false,
      initialNoteType: "argument_quote",
      anchorRect: toAnchorRect(range.getBoundingClientRect?.(), pEl),
    };
  }

  function handleParagraphClick(e: MouseEvent, paragraphIndex: number, paraText: string) {
    if (justHandledSelection) {
      justHandledSelection = false;
      return;
    }
    if (e.detail < 2 && !e.shiftKey && hasNonCollapsedSelection()) {
      return;
    }

    const targetEl = e.target as HTMLElement | null;
    const markEl = targetEl?.closest?.("mark[data-annotation-id]");
    if (markEl && !e.shiftKey && e.detail < 2) {
      return;
    }

    const pEl = e.currentTarget as HTMLElement;
    const caretOffset = resolveCaretOffset(pEl, e);
    const mode: "word" | "sentence" = e.shiftKey || e.detail >= 2 ? "sentence" : "word";
    openWordOrSentencePopover(pEl, paragraphIndex, paraText, caretOffset, mode, e);
  }

  function handleParagraphDoubleClick(e: MouseEvent, paragraphIndex: number, paraText: string) {
    const pEl = e.currentTarget as HTMLElement;
    const caretOffset = resolveCaretOffset(pEl, e);
    openWordOrSentencePopover(pEl, paragraphIndex, paraText, caretOffset, "sentence", e);
  }

  function handleMarkClick(e: MouseEvent, ann: EditorialAnnotation) {
    if (hasNonCollapsedSelection()) return;
    if (e.shiftKey || e.detail >= 2) return;
    e.stopPropagation();
    draft = null;
    activeAnnotationId = ann.id;
  }

  function handleMarkKeydown(e: KeyboardEvent, ann: EditorialAnnotation) {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      e.stopPropagation();
      draft = null;
      activeAnnotationId = ann.id;
    }
  }

  function openMarkdownEditor() {
    if (!article) return;
    editTitle = article.title;
    editBody = article.paragraphs.join("\n\n");
    editorTab = "write";
    editingMarkdown = true;
    draft = null;
    actionError = null;
  }

  function updateMarkdownTextarea(
    replaceStart: number,
    replaceEnd: number,
    replacement: string,
    nextSelStart: number,
    nextSelEnd: number
  ) {
    const el = editTextareaEl;
    if (!el) return;
    const prevScrollTop = el.scrollTop;
    const prevScrollLeft = el.scrollLeft;
    const hasWindow = typeof window !== "undefined";
    const prevWinX = hasWindow ? window.scrollX : 0;
    const prevWinY = hasWindow ? window.scrollY : 0;
    const nextValue = editBody.slice(0, replaceStart) + replacement + editBody.slice(replaceEnd);

    if (typeof el.setRangeText === "function") {
      el.setRangeText(replacement, replaceStart, replaceEnd, "preserve");
    }
    editBody = nextValue;

    const restorePosition = () => {
      if (!editTextareaEl) return;
      editTextareaEl.focus({ preventScroll: true });
      editTextareaEl.setSelectionRange(nextSelStart, nextSelEnd);
      editTextareaEl.scrollTop = prevScrollTop;
      editTextareaEl.scrollLeft = prevScrollLeft;
      if (
        hasWindow &&
        typeof window.scrollTo === "function" &&
        (window.scrollX !== prevWinX || window.scrollY !== prevWinY)
      ) {
        window.scrollTo(prevWinX, prevWinY);
      }
    };

    restorePosition();
    void tick().then(() => {
      restorePosition();
      if (typeof requestAnimationFrame === "function") {
        requestAnimationFrame(() => {
          if (!editTextareaEl) return;
          editTextareaEl.scrollTop = prevScrollTop;
          editTextareaEl.scrollLeft = prevScrollLeft;
        });
      }
    });
  }

  function applyWrapFormat(marker: string) {
    if (!editTextareaEl) return;
    const start = editTextareaEl.selectionStart ?? 0;
    const end = editTextareaEl.selectionEnd ?? start;
    const selected = editBody.slice(start, end) || "text";
    const replacement = `${marker}${selected}${marker}`;
    const nextStart = start + marker.length;
    const nextEnd = nextStart + selected.length;
    updateMarkdownTextarea(start, end, replacement, nextStart, nextEnd);
  }

  function applyLinePrefix(prefix: string) {
    if (!editTextareaEl) return;
    const pos = editTextareaEl.selectionStart ?? 0;
    const lineStart = pos === 0 ? 0 : editBody.lastIndexOf("\n", pos - 1) + 1;
    const rawLineEnd = editBody.indexOf("\n", pos);
    const lineEnd = rawLineEnd === -1 ? editBody.length : rawLineEnd;
    const line = editBody.slice(lineStart, lineEnd);
    const stripped = line.replace(/^(?:###\s+|##\s+|#\s+|>\s+|[-*+]\s+)/, "");
    const nextLine = line.startsWith(prefix) ? stripped : `${prefix}${stripped}`;
    const cursorPos = Math.min(
      lineStart + nextLine.length,
      Math.max(lineStart, pos + (nextLine.length - line.length))
    );
    updateMarkdownTextarea(lineStart, lineEnd, nextLine, cursorPos, cursorPos);
  }

  let previewBlocks = $derived(
    editBody
      .split(/\n\s*\n/)
      .map((b) => b.trim())
      .filter(Boolean)
      .map((b) => segmentFormattedParagraph(b, []))
  );

  function handleSaveMarkdown(e: SubmitEvent) {
    e.preventDefault();
    if (!article || savingMarkdown) return;
    const nextTitle = editTitle.trim();
    const nextBody = editBody.trim();
    if (!nextTitle || !nextBody) {
      actionError = "Title and body cannot be empty.";
      return;
    }

    const nextParagraphs = nextBody
      .split(/\n\s*\n/)
      .map((block) => block.trim())
      .filter(Boolean);
    if (nextParagraphs.length === 0) {
      actionError = "Body cannot be empty.";
      return;
    }

    const prevArticle = article;
    const targetId = article.id;
    const plainParagraphs = nextParagraphs.map((p) => parseMarkdownBlock(p).plainText);
    const wordCount = plainParagraphs.reduce(
      (sum, p) => sum + p.split(/\s+/).filter(Boolean).length,
      0
    );
    const readingTimeMin = Math.max(1, Math.round(wordCount / 220));
    const joinedPreview = plainParagraphs.slice(0, 2).join(" ").trim();
    const nextSummary =
      joinedPreview.length > 260 ? `${joinedPreview.slice(0, 257).trimEnd()}...` : joinedPreview;
    const reanchoredAnns = reanchorAnnotationsLocally(prevArticle.annotations, nextParagraphs);

    article = {
      ...prevArticle,
      title: nextTitle,
      paragraphs: nextParagraphs,
      word_count: wordCount,
      reading_time_min: readingTimeMin,
      summary: nextSummary,
      annotations: reanchoredAnns,
      annotation_count: reanchoredAnns.length,
    };
    setCachedArticle(article);
    patchCachedArticleSummary(targetId, {
      title: nextTitle,
      word_count: wordCount,
      reading_time_min: readingTimeMin,
      summary: nextSummary,
      annotation_count: reanchoredAnns.length,
    });
    invalidateNotebookCaches();
    editingMarkdown = false;
    actionError = null;
    beginSync();

    void updateEditorial(targetId, {
      title: nextTitle,
      body_markdown: nextBody,
    })
      .then((updated) => {
        if (article && article.id === targetId) {
          const prevIds = new Set(prevArticle.annotations.map((a) => a.id));
          const extraAnns = article.annotations.filter(
            (a) => !prevIds.has(a.id) && !updated.annotations.some((u) => u.id === a.id)
          );
          const mergedAnns = [...updated.annotations, ...extraAnns];
          article = {
            ...updated,
            annotations: mergedAnns,
            annotation_count: mergedAnns.length,
          };
          setCachedArticle(article);
          patchCachedArticleSummary(targetId, {
            title: updated.title,
            word_count: updated.word_count,
            reading_time_min: updated.reading_time_min,
            summary: updated.summary,
            annotation_count: mergedAnns.length,
          });
        } else {
          setCachedArticle(updated);
          patchCachedArticleSummary(targetId, {
            title: updated.title,
            word_count: updated.word_count,
            reading_time_min: updated.reading_time_min,
            summary: updated.summary,
            annotation_count: updated.annotation_count,
          });
        }
      })
      .catch((err) => {
        if (article && article.id === targetId) {
          article = prevArticle;
        }
        setCachedArticle(prevArticle);
        patchCachedArticleSummary(targetId, {
          title: prevArticle.title,
          word_count: prevArticle.word_count,
          reading_time_min: prevArticle.reading_time_min,
          summary: prevArticle.summary,
          annotation_count: prevArticle.annotations.length,
        });
        actionError = err instanceof Error ? err.message : "Failed to save edited article";
      })
      .finally(() => {
        endSync();
      });
  }

  function handleSwitchScope(nextScope: "word" | "sentence") {
    if (!draft || !article) return;
    const paraText = parseMarkdownBlock(article.paragraphs[draft.paragraphIndex] ?? "").plainText;
    const bounds =
      nextScope === "sentence"
        ? findSentenceBounds(paraText, draft.caretOffset, article.language)
        : findWordBounds(paraText, draft.caretOffset, article.language);
    if (!bounds) return;

    draft = {
      ...draft,
      mode: nextScope,
      startOffset: bounds.start,
      endOffset: bounds.end,
      quoteText: bounds.text,
      initialNoteType: nextScope === "word" ? "vocabulary" : "argument_quote",
    };
  }

  function handleSavePopover(payload: {
    note_type: NoteType;
    theme_id: string | null;
    note_body: string;
  }) {
    if (!article || !draft) return;
    const targetArticleId = article.id;
    const tempId = `temp_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
    const nowIso = new Date().toISOString();
    const createInput = {
      article_id: targetArticleId,
      paragraph_index: draft.paragraphIndex,
      start_offset: draft.startOffset,
      end_offset: draft.endOffset,
      quote_text: draft.quoteText,
      note_type: payload.note_type,
      theme_id: payload.theme_id,
      note_body: payload.note_body,
    };
    const optimisticAnn: EditorialAnnotation = {
      id: tempId,
      article_id: targetArticleId,
      paragraph_index: createInput.paragraph_index,
      start_offset: createInput.start_offset,
      end_offset: createInput.end_offset,
      quote_text: createInput.quote_text,
      note_type: createInput.note_type,
      theme_id: createInput.theme_id ?? null,
      note_body: createInput.note_body,
      created_at: nowIso,
      updated_at: nowIso,
    };

    const nextAnnotations = [...article.annotations, optimisticAnn];
    article = {
      ...article,
      annotations: nextAnnotations,
      annotation_count: nextAnnotations.length,
    };
    setCachedArticle(article);
    patchCachedArticleSummary(targetArticleId, { annotation_count: nextAnnotations.length });
    invalidateNotebookCaches();

    activeAnnotationId = tempId;
    popoverError = null;
    actionError = null;
    draft = null;
    window.getSelection()?.removeAllRanges?.();

    beginSync();
    const req = createAnnotation(createInput);
    pendingCreates.set(tempId, req);

    void req
      .then((created) => {
        pendingCreates.delete(tempId);
        if (cancelledTempIds.has(tempId)) {
          cancelledTempIds.delete(tempId);
          pendingTempEdits.delete(tempId);
          beginSync();
          void deleteAnnotation(created.id)
            .catch(() => {})
            .finally(() => {
              endSync();
            });
          return;
        }

        tempToRealId.set(tempId, created.id);
        const queuedEdit = pendingTempEdits.get(tempId);
        if (queuedEdit) {
          pendingTempEdits.delete(tempId);
        }

        const reconciled: EditorialAnnotation = queuedEdit
          ? {
              ...created,
              note_type: queuedEdit.note_type ?? created.note_type,
              theme_id:
                queuedEdit.theme_id !== undefined ? queuedEdit.theme_id : created.theme_id,
              note_body: queuedEdit.note_body ?? created.note_body,
            }
          : created;

        if (article && article.id === targetArticleId) {
          const updatedAnns = article.annotations.map((item) =>
            item.id === tempId ? reconciled : item
          );
          article = {
            ...article,
            annotations: updatedAnns,
            annotation_count: updatedAnns.length,
          };
          setCachedArticle(article);
        } else {
          const cached = getCachedArticle(targetArticleId);
          if (cached) {
            const updatedAnns = cached.annotations.map((item) =>
              item.id === tempId ? reconciled : item
            );
            setCachedArticle({
              ...cached,
              annotations: updatedAnns,
              annotation_count: updatedAnns.length,
            });
          }
        }
        if (activeAnnotationId === tempId) {
          activeAnnotationId = created.id;
        }
        invalidateNotebookCaches();

        if (queuedEdit) {
          beginSync();
          void updateAnnotation(created.id, queuedEdit)
            .then((finalAnn) => {
              if (article && article.id === targetArticleId) {
                article = {
                  ...article,
                  annotations: article.annotations.map((item) =>
                    item.id === created.id ? finalAnn : item
                  ),
                };
                setCachedArticle(article);
              }
              invalidateNotebookCaches();
            })
            .catch((err) => {
              actionError = err instanceof Error ? err.message : "Failed to update highlight";
            })
            .finally(() => {
              endSync();
            });
        }
      })
      .catch((err) => {
        pendingCreates.delete(tempId);
        cancelledTempIds.delete(tempId);
        pendingTempEdits.delete(tempId);
        if (article && article.id === targetArticleId) {
          const filtered = article.annotations.filter((item) => item.id !== tempId);
          article = {
            ...article,
            annotations: filtered,
            annotation_count: filtered.length,
          };
          setCachedArticle(article);
          patchCachedArticleSummary(targetArticleId, { annotation_count: filtered.length });
        } else {
          const cached = getCachedArticle(targetArticleId);
          if (cached) {
            const filtered = cached.annotations.filter((item) => item.id !== tempId);
            setCachedArticle({
              ...cached,
              annotations: filtered,
              annotation_count: filtered.length,
            });
            patchCachedArticleSummary(targetArticleId, { annotation_count: filtered.length });
          }
        }
        if (activeAnnotationId === tempId) {
          activeAnnotationId = null;
        }
        actionError =
          err instanceof Error
            ? `Could not save highlight: ${err.message}`
            : "Could not save highlight";
      })
      .finally(() => {
        endSync();
      });
  }

  function handleUpdateAnnotation(id: string, input: UpdateAnnotationInput) {
    if (!article) return;
    const targetArticleId = article.id;
    const snapshot = article.annotations.find((item) => item.id === id);
    if (!snapshot) return;

    const optimistic: EditorialAnnotation = {
      ...snapshot,
      note_type: input.note_type ?? snapshot.note_type,
      theme_id: input.theme_id !== undefined ? input.theme_id : snapshot.theme_id,
      note_body: input.note_body ?? snapshot.note_body,
      updated_at: new Date().toISOString(),
    };
    article = {
      ...article,
      annotations: article.annotations.map((item) => (item.id === id ? optimistic : item)),
    };
    setCachedArticle(article);
    invalidateNotebookCaches();
    actionError = null;

    if (pendingCreates.has(id)) {
      pendingTempEdits.set(id, { ...(pendingTempEdits.get(id) ?? {}), ...input });
      return;
    }

    const realId = tempToRealId.get(id) ?? id;
    beginSync();
    void updateAnnotation(realId, input)
      .then((updated) => {
        if (article && article.id === targetArticleId) {
          article = {
            ...article,
            annotations: article.annotations.map((item) =>
              item.id === id || item.id === realId ? updated : item
            ),
          };
          setCachedArticle(article);
        }
        invalidateNotebookCaches();
      })
      .catch((err) => {
        if (article && article.id === targetArticleId) {
          article = {
            ...article,
            annotations: article.annotations.map((item) =>
              item.id === id || item.id === realId ? snapshot : item
            ),
          };
          setCachedArticle(article);
        }
        actionError =
          err instanceof Error
            ? `Could not update highlight: ${err.message}`
            : "Could not update highlight";
      })
      .finally(() => {
        endSync();
      });
  }

  function handleDeleteAnnotation(id: string) {
    if (!article) return;
    const targetArticleId = article.id;
    const snapshot = article.annotations.find((item) => item.id === id);
    if (!snapshot) return;
    const wasActive = activeAnnotationId === id;

    const nextAnnotations = article.annotations.filter((item) => item.id !== id);
    article = {
      ...article,
      annotations: nextAnnotations,
      annotation_count: nextAnnotations.length,
    };
    setCachedArticle(article);
    patchCachedArticleSummary(targetArticleId, { annotation_count: nextAnnotations.length });
    invalidateNotebookCaches();
    if (wasActive) {
      activeAnnotationId = null;
    }
    actionError = null;

    if (pendingCreates.has(id)) {
      cancelledTempIds.add(id);
      pendingTempEdits.delete(id);
      return;
    }

    const realId = tempToRealId.get(id) ?? id;
    beginSync();
    void deleteAnnotation(realId)
      .then(() => {
        invalidateNotebookCaches();
      })
      .catch((err) => {
        if (article && article.id === targetArticleId) {
          const restored = [...article.annotations, snapshot];
          article = {
            ...article,
            annotations: restored,
            annotation_count: restored.length,
          };
          setCachedArticle(article);
          patchCachedArticleSummary(targetArticleId, { annotation_count: restored.length });
          if (wasActive) {
            activeAnnotationId = snapshot.id;
          }
        }
        actionError =
          err instanceof Error
            ? `Could not delete highlight: ${err.message}`
            : "Could not delete highlight";
      })
      .finally(() => {
        endSync();
      });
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
</script>

<section class="reader-shell" aria-label="Editorial Reader">
  {#if loading}
    <div class="reader-state">Loading editorial...</div>
  {:else if error}
    <div class="reader-state error" role="alert">
      <p>{error}</p>
      <button type="button" class="tool-btn" onclick={onBack}>← Back to Editorials</button>
    </div>
  {:else if article}
    <div class="reader-toolbar">
      <div class="toolbar-left">
        <button type="button" class="tool-btn back-btn" onclick={onBack}>
          ← Back to Editorials
        </button>

        <button
          type="button"
          class="tool-btn"
          class:active={article.is_read}
          disabled={busyToolbar}
          onclick={toggleRead}
        >
          {article.is_read ? "✓ Read (Mark Unread)" : "Mark Read"}
        </button>

        <button
          type="button"
          class="tool-btn"
          class:bookmarked={article.is_bookmarked}
          aria-pressed={article.is_bookmarked}
          disabled={busyToolbar}
          onclick={toggleBookmark}
        >
          {article.is_bookmarked ? "★ Saved for Later" : "☆ Read Later"}
        </button>

        {#if article.url}
          <a
            href={article.url}
            target="_blank"
            rel="noopener noreferrer"
            class="tool-btn external-link"
          >
            External Source ↗
          </a>
        {/if}
      </div>

      <div class="toolbar-right">
        {#if pendingSyncCount > 0}
          <span class="sync-pill syncing" aria-live="polite">Syncing…</span>
        {:else if justSynced}
          <span class="sync-pill synced" aria-live="polite">✓ Saved</span>
        {/if}

        <div class="font-controls" role="group" aria-label="Reading font style and size">
          <button
            type="button"
            class="tool-btn"
            class:active={readerFont === "serif"}
            aria-pressed={readerFont === "serif"}
            title="Switch to Literata book serif"
            onclick={() => setReaderFont("serif")}
          >
            Serif
          </button>
          <button
            type="button"
            class="tool-btn"
            class:active={readerFont === "sans"}
            aria-pressed={readerFont === "sans"}
            title="Switch to Inter clean sans-serif"
            onclick={() => setReaderFont("sans")}
          >
            Sans
          </button>
          <button
            type="button"
            class="tool-btn"
            aria-label="Decrease font size"
            onclick={() => adjustFontSize(-0.08)}
          >
            A-
          </button>
          <button
            type="button"
            class="tool-btn"
            aria-label="Increase font size"
            onclick={() => adjustFontSize(0.08)}
          >
            A+
          </button>
        </div>

        <button
          type="button"
          class="tool-btn"
          class:active={editingMarkdown}
          aria-expanded={editingMarkdown}
          disabled={busyToolbar}
          onclick={() => (editingMarkdown ? (editingMarkdown = false) : openMarkdownEditor())}
        >
          {editingMarkdown ? "Close Editor" : "Edit Markdown"}
        </button>

        {#if themes.length > 0}
          <button
            type="button"
            class="tool-btn"
            class:active={editingThemes}
            aria-expanded={editingThemes}
            onclick={() => (editingThemes = !editingThemes)}
          >
            BCS Themes ({article.themes.length})
          </button>
        {/if}

        {#if confirmingDeleteArticle}
          <div class="delete-confirm">
            <span class="confirm-text">Delete?</span>
            <button
              type="button"
              class="tool-btn danger"
              disabled={busyToolbar}
              onclick={handleConfirmDeleteArticle}
            >
              Confirm Delete
            </button>
            <button
              type="button"
              class="tool-btn"
              disabled={busyToolbar}
              onclick={() => (confirmingDeleteArticle = false)}
            >
              Cancel
            </button>
          </div>
        {:else}
          <button
            type="button"
            class="tool-btn danger-outline"
            disabled={busyToolbar}
            onclick={() => (confirmingDeleteArticle = true)}
          >
            Delete
          </button>
        {/if}
      </div>
    </div>

    {#if editingThemes && themes.length > 0}
      <div class="theme-editor-bar" role="group" aria-label="Edit article BCS themes">
        <span class="theme-editor-label">Tag BCS Essay Themes:</span>
        {#each themes as t (t.id)}
          {@const active = article.themes.includes(t.id)}
          <button
            type="button"
            class="theme-chip"
            class:active
            aria-pressed={active}
            style:--chip-color={t.color}
            disabled={busyToolbar}
            onclick={() => toggleArticleTheme(t.id)}
          >
            {t.label}
          </button>
        {/each}
      </div>
    {/if}

    {#if actionError}
      <p class="reader-error" role="alert">{actionError}</p>
    {/if}

    {#if !hintDismissed}
      <div class="hint-bar">
        <span>
          Click any word to save vocabulary, Shift+click (or double-click) a sentence, or
          drag-select any passage to annotate.
        </span>
        <button
          type="button"
          class="hint-dismiss"
          aria-label="Dismiss reading hint"
          onclick={dismissHint}
        >
          Dismiss
        </button>
      </div>
    {/if}

    <div class="reader-grid" class:editing-md={editingMarkdown}>
      <article
        bind:this={readerCanvasEl}
        class="reading-canvas"
        lang={article.language}
        style:--reader-font-size="{fontSizeRem}rem"
      >
        <header class="article-head">
          <div class="article-meta">
            <span class="badge">{article.source_name}</span>
            <span class="badge scope-{article.scope}">
              {article.scope === "bangladesh" ? "Bangladesh" : "International"}
            </span>
            <span>{formatDate(article.published_at)}</span>
            <span>{article.reading_time_min} min read · {article.word_count} words</span>
          </div>

          <h1 class="article-title">{article.title}</h1>

          {#if article.author}
            <p class="article-author">By {article.author}</p>
          {/if}

          {#if article.themes.length > 0}
            <div class="article-themes">
              {#each article.themes as themeId (themeId)}
                {@const tMeta = themeMap.get(themeId)}
                <span
                  class="article-theme-tag"
                  style:--chip-color={tMeta?.color ?? "var(--brand)"}
                >
                  {tMeta?.label ?? themeId}
                </span>
              {/each}
            </div>
          {/if}

          {#if article.grade}
            {@const g = article.grade}
            <div class="bcs-grade-card" aria-label="BCS Evaluation Summary">
              <div class="grade-card-top">
                <span class="priority-badge {tierCssClass(g.priority_tier)}">
                  {PRIORITY_TIER_META[g.priority_tier].label} · {g.total_score}/100
                </span>
                <span class="grade-meta-chip">
                  {AUTHOR_TYPE_META[g.author_type].label}
                </span>
                <span class="grade-meta-chip">
                  {ANALYTICAL_MODE_META[g.analytical_mode].label}
                </span>
                {#each g.bcs_papers as paperId (paperId)}
                  <span class="grade-paper-chip">{BCS_PAPER_META[paperId].label}</span>
                {/each}
                <span class="grade-source-tag">
                  {g.grading_source === "llm"
                    ? `AI Graded (${g.grading_model ?? "Gemini"})`
                    : "Heuristic Baseline"}
                </span>
              </div>

              {#if g.verdict}
                <p class="grade-verdict">{g.verdict}</p>
              {/if}

              <div class="grade-meters">
                <span>Relevance <strong>{g.relevance_score}/35</strong> (BD {g.bd_relevance} · Global {g.global_influence})</span>
                <span>Depth <strong>{g.analytical_depth_score}/30</strong></span>
                <span>Author <strong>{g.author_authority_score}/15</strong></span>
                <span>Craft <strong>{g.essay_craft_score}/20</strong></span>
              </div>

              {#if g.author_bio}
                <p class="grade-author-bio">Author background: {g.author_bio}</p>
              {/if}
            </div>
          {/if}
        </header>

{#snippet renderInlineText(seg: FormattedParagraphSegment)}
  {#if seg.code}
    <code class="md-code">{seg.text}</code>
  {:else if seg.bold && seg.italic}
    <strong><em>{seg.text}</em></strong>
  {:else if seg.bold}
    <strong>{seg.text}</strong>
  {:else if seg.italic}
    <em>{seg.text}</em>
  {:else}
    {seg.text}
  {/if}
{/snippet}

{#snippet renderSegments(segments: FormattedParagraphSegment[])}
  {#each segments as seg (seg.start)}
    {#if seg.primaryAnnotation}
      {@const primary = seg.primaryAnnotation}
      <!-- svelte-ignore a11y_no_noninteractive_element_to_interactive_role -->
      <mark
        class="hl hl-{primary.note_type}"
        class:pulse={pulsingAnnotationId === primary.id}
        data-annotation-id={primary.id}
        tabindex="0"
        role="button"
        onclick={(e) => handleMarkClick(e, primary)}
        onkeydown={(e) => handleMarkKeydown(e, primary)}
      >{@render renderInlineText(seg)}</mark>
    {:else}
      {@render renderInlineText(seg)}
    {/if}
  {/each}
{/snippet}

        {#if editingMarkdown}
          <form class="md-editor" onsubmit={handleSaveMarkdown} aria-label="Edit editorial Markdown">
            <label class="md-title-field">
              <span class="md-field-label">Title</span>
              <input
                type="text"
                class="md-title-input"
                bind:value={editTitle}
                required
              />
            </label>

            <div class="md-toolbar">
              <div class="md-format-btns" role="group" aria-label="Markdown formatting">
                <button type="button" class="md-btn" onmousedown={(e) => e.preventDefault()} onclick={() => applyLinePrefix("# ")} title="Heading 1">H1</button>
                <button type="button" class="md-btn" onmousedown={(e) => e.preventDefault()} onclick={() => applyLinePrefix("## ")} title="Heading 2">H2</button>
                <button type="button" class="md-btn" onmousedown={(e) => e.preventDefault()} onclick={() => applyLinePrefix("### ")} title="Heading 3">H3</button>
                <button type="button" class="md-btn" onmousedown={(e) => e.preventDefault()} onclick={() => applyWrapFormat("**")} title="Bold"><strong>B</strong></button>
                <button type="button" class="md-btn" onmousedown={(e) => e.preventDefault()} onclick={() => applyWrapFormat("*")} title="Italic"><em>I</em></button>
                <button type="button" class="md-btn" onmousedown={(e) => e.preventDefault()} onclick={() => applyLinePrefix("> ")} title="Blockquote">Quote</button>
                <button type="button" class="md-btn" onmousedown={(e) => e.preventDefault()} onclick={() => applyLinePrefix("- ")} title="Bullet list">• List</button>
              </div>

              <div class="md-mode-tabs" role="tablist" aria-label="Markdown editor view">
                <button
                  type="button"
                  role="tab"
                  class="md-btn"
                  class:active={editorTab === "write"}
                  aria-selected={editorTab === "write"}
                  onclick={() => (editorTab = "write")}
                >
                  Write
                </button>
                <button
                  type="button"
                  role="tab"
                  class="md-btn"
                  class:active={editorTab === "preview"}
                  aria-selected={editorTab === "preview"}
                  onclick={() => (editorTab = "preview")}
                >
                  Preview
                </button>
              </div>
            </div>

            {#if editorTab === "write"}
              <textarea
                bind:this={editTextareaEl}
                class="md-textarea"
                rows={28}
                bind:value={editBody}
                aria-label="Article Markdown body"
                required
              ></textarea>
            {:else}
              <div class="article-body md-preview" class:sans-body={readerFont === "sans"}>
                {#each previewBlocks as block, idx (idx)}
                  {#if block.blockType === "h1"}
                    <h2 class="reader-block md-h1">{@render renderSegments(block.segments)}</h2>
                  {:else if block.blockType === "h2"}
                    <h3 class="reader-block md-h2">{@render renderSegments(block.segments)}</h3>
                  {:else if block.blockType === "h3"}
                    <h4 class="reader-block md-h3">{@render renderSegments(block.segments)}</h4>
                  {:else if block.blockType === "quote"}
                    <blockquote class="reader-block md-quote">{@render renderSegments(block.segments)}</blockquote>
                  {:else if block.blockType === "bullet"}
                    <p class="reader-block md-bullet">{@render renderSegments(block.segments)}</p>
                  {:else}
                    <p class="reader-block reader-para">{@render renderSegments(block.segments)}</p>
                  {/if}
                {/each}
              </div>
            {/if}

            <div class="md-editor-footer">
              <span class="md-hint">
                Separate blocks with a blank line. Existing highlights re-anchor automatically.
              </span>
              <div class="md-footer-actions">
                <button
                  type="button"
                  class="tool-btn"
                  disabled={savingMarkdown}
                  onclick={() => (editingMarkdown = false)}
                >
                  Cancel
                </button>
                <button type="submit" class="tool-btn save-md-btn" disabled={savingMarkdown}>
                  {savingMarkdown ? "Saving..." : "Save Changes"}
                </button>
              </div>
            </div>
          </form>
        {:else}
          <div class="article-body" class:sans-body={readerFont === "sans"}>
            {#each article.paragraphs as para, pIdx (pIdx)}
              {@const pAnns = annotationsByParagraph.get(pIdx) ?? []}
              {@const parsed = segmentFormattedParagraph(para, pAnns)}
              {#if parsed.blockType === "h1"}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <h2
                  class="reader-block md-h1"
                  data-paragraph-index={pIdx}
                  onmouseup={(e) => handleParagraphMouseUp(e, pIdx, parsed.plainText)}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                  ondblclick={(e) => handleParagraphDoubleClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</h2>
              {:else if parsed.blockType === "h2"}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <h3
                  class="reader-block md-h2"
                  data-paragraph-index={pIdx}
                  onmouseup={(e) => handleParagraphMouseUp(e, pIdx, parsed.plainText)}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                  ondblclick={(e) => handleParagraphDoubleClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</h3>
              {:else if parsed.blockType === "h3"}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <h4
                  class="reader-block md-h3"
                  data-paragraph-index={pIdx}
                  onmouseup={(e) => handleParagraphMouseUp(e, pIdx, parsed.plainText)}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                  ondblclick={(e) => handleParagraphDoubleClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</h4>
              {:else if parsed.blockType === "quote"}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <blockquote
                  class="reader-block md-quote"
                  data-paragraph-index={pIdx}
                  onmouseup={(e) => handleParagraphMouseUp(e, pIdx, parsed.plainText)}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                  ondblclick={(e) => handleParagraphDoubleClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</blockquote>
              {:else if parsed.blockType === "bullet"}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <p
                  class="reader-block md-bullet"
                  data-paragraph-index={pIdx}
                  onmouseup={(e) => handleParagraphMouseUp(e, pIdx, parsed.plainText)}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                  ondblclick={(e) => handleParagraphDoubleClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</p>
              {:else}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <p
                  class="reader-block reader-para"
                  data-paragraph-index={pIdx}
                  onmouseup={(e) => handleParagraphMouseUp(e, pIdx, parsed.plainText)}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                  ondblclick={(e) => handleParagraphDoubleClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</p>
              {/if}
            {/each}
          </div>
        {/if}
      </article>

      <div class="sidebar-column">
        <NotesSidebar
          annotations={article.annotations}
          {themes}
          {activeAnnotationId}
          onSelectAnnotation={(id) => {
            void focusAndScrollToAnnotation(id);
          }}
          onUpdateAnnotation={handleUpdateAnnotation}
          onDeleteAnnotation={handleDeleteAnnotation}
        />
      </div>
    </div>

    <AnnotationPopover
      open={draft !== null}
      anchorRect={draft?.anchorRect ?? null}
      quoteText={draft?.quoteText ?? ""}
      mode={draft?.mode ?? "word"}
      canToggleWordSentence={draft?.canToggleWordSentence ?? false}
      initialNoteType={draft?.initialNoteType ?? "vocabulary"}
      initialThemeId={article.themes[0] ?? null}
      {themes}
      saving={savingAnnotation}
      error={popoverError}
      onSwitchScope={handleSwitchScope}
      onSave={handleSavePopover}
      onClose={() => {
        draft = null;
        popoverError = null;
      }}
    />
  {/if}
</section>

<style>
  .reader-shell {
    padding-top: 16px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .reader-state {
    padding: 40px 20px;
    text-align: center;
    color: var(--muted);
  }

  .reader-state.error {
    color: var(--crimson);
  }

  .reader-toolbar {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
  }

  .toolbar-left,
  .toolbar-right,
  .font-controls,
  .delete-confirm {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }

  .tool-btn {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 5px 11px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    font-size: 0.82rem;
    font-weight: 600;
    cursor: pointer;
    text-decoration: none;
  }

  .tool-btn:hover:not(:disabled) {
    border-color: var(--brand);
  }

  .tool-btn.active {
    background: var(--brand-soft);
    border-color: var(--brand);
    color: var(--brand);
  }

  .tool-btn.bookmarked {
    background: var(--amber-soft);
    border-color: var(--amber);
    color: var(--amber);
  }

  .tool-btn.danger {
    background: var(--crimson);
    border-color: var(--crimson);
    color: #ffffff;
  }

  .tool-btn.danger-outline {
    color: var(--crimson);
  }

  .confirm-text {
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--crimson);
  }

  .sync-pill {
    font-size: 0.74rem;
    font-weight: 600;
    padding: 3px 9px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--surface-muted);
    color: var(--muted);
  }

  .sync-pill.syncing {
    color: var(--brand);
    border-color: var(--brand);
    background: var(--brand-soft);
  }

  .sync-pill.synced {
    color: var(--emerald);
    border-color: var(--emerald);
    background: var(--emerald-soft);
  }

  .theme-editor-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
  }

  .theme-editor-label {
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--muted);
    margin-inline-end: 4px;
  }

  .theme-chip {
    padding: 4px 10px;
    border: 1px solid var(--border);
    border-radius: 999px;
    background: var(--surface-muted);
    font-size: 0.78rem;
    font-weight: 600;
    cursor: pointer;
  }

  .theme-chip.active {
    background: var(--brand-soft);
    border-color: var(--chip-color, var(--brand));
    color: var(--ink);
  }

  .reader-error {
    margin: 0;
    padding: 8px 12px;
    border-radius: 6px;
    background: var(--crimson-soft);
    color: var(--crimson);
    font-size: 0.85rem;
  }

  .hint-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 9px 14px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--brand-soft);
    font-size: 0.84rem;
  }

  .hint-dismiss {
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    padding: 3px 9px;
    font-size: 0.76rem;
    font-weight: 600;
    cursor: pointer;
    flex-shrink: 0;
  }

  .reader-grid {
    display: grid;
    grid-template-columns: minmax(0, 68ch) 340px;
    justify-content: space-between;
    align-items: start;
    gap: 28px;
  }

  .reader-grid.editing-md {
    grid-template-columns: minmax(0, 1fr) 300px;
    gap: 20px;
  }

  .reading-canvas {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 28px 32px;
  }

  .article-head {
    padding-bottom: 18px;
    margin-bottom: 20px;
    border-bottom: 1px solid var(--border);
  }

  .article-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    font-size: 0.8rem;
    color: var(--muted);
    margin-bottom: 10px;
  }

  .badge {
    padding: 2px 8px;
    border-radius: 999px;
    font-weight: 600;
    background: var(--surface-muted);
    color: var(--ink);
  }

  .badge.scope-bangladesh {
    background: var(--brand-soft);
    color: var(--brand);
  }

  .badge.scope-international {
    background: var(--amber-soft);
    color: var(--amber);
  }

  .article-title {
    margin: 0;
    font-family: var(--font-serif);
    font-size: clamp(1.5rem, 2.8vw, 2.05rem);
    line-height: 1.24;
  }

  .article-author {
    margin: 8px 0 0;
    color: var(--muted);
    font-size: 0.9rem;
  }

  .article-themes {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 12px;
  }

  .article-theme-tag {
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 600;
    background: var(--bg);
    border: 1px solid var(--border);
    border-inline-start: 3px solid var(--chip-color, var(--brand));
  }

  .bcs-grade-card {
    margin-top: 14px;
    padding: 12px 14px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .grade-card-top {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    font-size: 0.76rem;
  }

  .priority-badge {
    padding: 2px 9px;
    border-radius: 999px;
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

  .grade-meta-chip {
    padding: 2px 8px;
    border-radius: 6px;
    background: var(--surface-muted);
    font-weight: 600;
  }

  .grade-paper-chip {
    padding: 2px 8px;
    border-radius: 6px;
    border: 1px solid var(--border);
    color: var(--muted);
    font-weight: 600;
  }

  .grade-source-tag {
    margin-inline-start: auto;
    color: var(--muted);
    font-size: 0.74rem;
  }

  .grade-verdict {
    margin: 0;
    font-size: 0.88rem;
    font-weight: 500;
  }

  .grade-meters {
    display: flex;
    flex-wrap: wrap;
    gap: 10px 16px;
    font-size: 0.8rem;
    color: var(--muted);
  }

  .grade-meters strong {
    color: var(--ink);
  }

  .grade-author-bio {
    margin: 0;
    font-size: 0.78rem;
    color: var(--muted);
    font-style: italic;
  }

  .article-body {
    font-family: var(--font-reader-serif);
    font-weight: 400;
    font-optical-sizing: auto;
    font-size: var(--reader-font-size, 1.15rem);
    line-height: 1.82;
    letter-spacing: 0.004em;
  }

  .article-body.sans-body {
    font-family: var(--font-reader-sans);
    line-height: 1.72;
    letter-spacing: 0;
  }

  .reading-canvas[lang="bn"] .article-body {
    line-height: 1.92;
  }

  .reader-para {
    margin: 0 0 1.2em;
    cursor: text;
  }

  .reader-block {
    cursor: text;
  }

  .md-h1 {
    font-family: var(--font-serif);
    font-size: 1.42em;
    line-height: 1.3;
    margin: 1.5em 0 0.6em;
    font-weight: 700;
  }

  .md-h2 {
    font-family: var(--font-serif);
    font-size: 1.24em;
    line-height: 1.35;
    margin: 1.35em 0 0.55em;
    font-weight: 700;
  }

  .md-h3 {
    font-family: var(--font-serif);
    font-size: 1.08em;
    line-height: 1.4;
    margin: 1.2em 0 0.45em;
    font-weight: 600;
    color: var(--ink);
  }

  .article-body > .reader-block:first-child {
    margin-top: 0;
  }

  .md-quote {
    margin: 0 0 1.2em;
    padding: 0.35em 0 0.35em 1.05em;
    border-inline-start: 3px solid var(--brand);
    color: var(--muted);
    font-style: italic;
  }

  .md-bullet {
    position: relative;
    margin: 0 0 0.8em;
    padding-inline-start: 1.25em;
  }

  .md-bullet::before {
    content: "•";
    position: absolute;
    inset-inline-start: 0.25em;
    color: var(--brand);
    font-weight: 700;
  }

  .md-code {
    padding: 0.08em 0.32em;
    border-radius: 4px;
    background: var(--surface-muted);
    font-size: 0.88em;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  }

  .reader-para:last-child,
  .md-bullet:last-child,
  .md-quote:last-child {
    margin-bottom: 0;
  }

  .md-editor {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  .md-title-field {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .md-field-label {
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--muted);
  }

  .md-title-input,
  .md-textarea {
    width: 100%;
    padding: 9px 11px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    color: var(--ink);
  }

  .md-title-input {
    font-family: var(--font-serif);
    font-size: 1.15rem;
    font-weight: 700;
  }

  .md-textarea {
    min-height: clamp(480px, 68vh, 860px);
    padding: 14px 16px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.96rem;
    line-height: 1.65;
    resize: vertical;
  }

  .md-toolbar {
    position: sticky;
    top: 0;
    z-index: 2;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    padding: 8px 0;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
  }

  .md-format-btns,
  .md-mode-tabs,
  .md-footer-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .md-btn {
    padding: 4px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    font-size: 0.78rem;
    font-weight: 600;
    cursor: pointer;
  }

  .md-btn:hover {
    border-color: var(--brand);
  }

  .md-btn.active {
    background: var(--brand-soft);
    border-color: var(--brand);
    color: var(--brand);
  }

  .md-preview {
    padding: 14px 16px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
    min-height: clamp(480px, 68vh, 860px);
  }

  .md-editor-footer {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
  }

  .md-hint {
    font-size: 0.78rem;
    color: var(--muted);
  }

  .save-md-btn {
    background: var(--brand);
    border-color: var(--brand);
    color: #ffffff;
  }

  .sidebar-column {
    position: sticky;
    top: 16px;
    max-height: calc(100vh - 32px);
    overflow-y: auto;
  }

  @media (max-width: 960px) {
    .reader-grid,
    .reader-grid.editing-md {
      grid-template-columns: 1fr;
    }

    .reading-canvas {
      padding: 20px 18px;
    }

    .sidebar-column {
      position: static;
      max-height: none;
      overflow: visible;
    }
  }
</style>
