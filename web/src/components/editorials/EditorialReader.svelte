<script lang="ts">
  import { onDestroy, onMount, tick } from "svelte";
  import { formatBstDateTime } from "../../lib/dateFormat";
  import {
    applyLinePrefixEdit,
    applyWrapFormatEdit,
    findParagraphBounds,
    findSentenceBounds,
    findWordBounds,
    normalizeEditorialParagraph,
    parseMarkdownBlock,
    resolveParagraphOffset,
    resolveSelectionInArticle,
    segmentFormattedParagraph,
    splitIntoEditorialParagraphs,
    type FormattedParagraphSegment,
    type ResolvedArticleSelection,
    type TextEditResult,
  } from "../../lib/editorialText";
  import { getEditorialSession } from "../../lib/editorialSession";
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
    isAdmin?: boolean;
    isAuthenticated?: boolean;
    onOpenAuth?: (mode: "signin" | "signup") => void;
    onBack: () => void;
    onDeleted?: () => void;
  }

  let {
    articleId,
    focusAnnotationId = null,
    isAdmin = true,
    isAuthenticated = true,
    onOpenAuth = () => {},
    onBack,
    onDeleted,
  }: Props = $props();

  interface PendingDraft {
    paragraphIndex: number;
    startOffset: number;
    endOffset: number;
    quoteText: string;
    caretOffset: number;
    mode: "word" | "sentence" | "paragraph" | "range";
    canToggleWordSentence: boolean;
    initialNoteType: NoteType;
    anchorRect: AnchorRect | null;
    infoNotice?: string | null;
  }

  const SINGLE_CLICK_DELAY_MS = 240;
  const SLOW_DBLCLICK_GRACE_MS = 650;
  const SELECTION_DEBOUNCE_MS = 120;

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
  let canEditArticle = $derived(
    Boolean(article && ((article.is_personal && isAuthenticated) || (!article.is_personal && isAdmin)))
  );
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
  let editTextareaEl: HTMLTextAreaElement | undefined = $state();
  let confirmingDeleteArticle = $state(false);
  let busyToolbar = $state(false);

  const session = getEditorialSession();
  const initialSync = session.getSyncState();
  let pendingSyncCount = $state(initialSync.pendingSyncCount);
  let justSynced = $state(initialSync.justSynced);

  let activeAnnotationId: string | null = $state(null);
  let pulsingAnnotationId: string | null = $state(null);

  let draft: PendingDraft | null = $state(null);
  let pendingSelection: ResolvedArticleSelection | null = $state(null);
  let mobileNotesOpen = $state(false);
  let popoverError: string | null = $state(null);

  let readerCanvasEl: HTMLElement | undefined = $state();
  let articleBodyEl: HTMLElement | undefined = $state();
  let sidebarColumnEl: HTMLElement | undefined = $state();
  let pulseTimer: ReturnType<typeof setTimeout> | null = null;
  let selectionTimer: ReturnType<typeof setTimeout> | null = null;
  let singleClickTimer: ReturnType<typeof setTimeout> | null = null;
  let selectionChangeTimer: ReturnType<typeof setTimeout> | null = null;
  let scrollSaveTimer: ReturnType<typeof setTimeout> | null = null;
  let justHandledSelection = false;
  let lastPointerType = "";
  let hadSelectionOnPointerDown = false;
  let plainClickDraftOpenedAt = 0;
  let destroyed = false;
  let loadSeq = 0;
  let scrollRestoredForId: string | null = null;

  let themeMap = $derived(new Map(themes.map((t) => [t.id, t])));
  let plainParagraphs = $derived(
    article ? article.paragraphs.map((p) => parseMarkdownBlock(p).plainText) : []
  );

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

  function cancelPendingSingleClick() {
    if (singleClickTimer !== null) {
      clearTimeout(singleClickTimer);
      singleClickTimer = null;
    }
  }

  function clearSelectionChangeTimer() {
    if (selectionChangeTimer !== null) {
      clearTimeout(selectionChangeTimer);
      selectionChangeTimer = null;
    }
  }

  function isCoarsePointer(): boolean {
    return (
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(pointer: coarse)").matches
    );
  }

  function isTouchInteraction(): boolean {
    return lastPointerType === "touch" || isCoarsePointer();
  }

  function dismissRecentPlainClickDraft() {
    if (
      draft?.mode === "word" &&
      plainClickDraftOpenedAt > 0 &&
      Date.now() - plainClickDraftOpenedAt < SLOW_DBLCLICK_GRACE_MS
    ) {
      draft = null;
      plainClickDraftOpenedAt = 0;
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
      if (destroyed || article?.id !== id) return;
      try {
        const savedScroll = sessionStorage.getItem(`bdnews-reader-scroll:${id}`);
        if (typeof window.scrollTo === "function") {
          const y = savedScroll ? Number(savedScroll) : 0;
          window.scrollTo({ top: Number.isFinite(y) && y > 0 ? y : 0 });
        }
      } catch {
        if (typeof window.scrollTo === "function") {
          window.scrollTo({ top: 0 });
        }
      }
    }
    if (!destroyed && article?.id === id) {
      scrollRestoredForId = id;
    }
  }

  async function loadReaderData(id: string) {
    const seq = ++loadSeq;
    scrollRestoredForId = null;
    const cached = session.getCachedArticle(id);
    const cachedMeta = session.getCachedMeta();

    error = null;
    actionError = null;
    draft = null;
    pendingSelection = null;
    mobileNotesOpen = false;
    plainClickDraftOpenedAt = 0;
    cancelPendingSingleClick();
    clearSelectionChangeTimer();
    confirmingDeleteArticle = false;
    editingThemes = false;
    editingMarkdown = false;
    busyToolbar = false;

    if (cachedMeta) {
      themes = cachedMeta.themes;
    } else {
      void session
        .fetchMeta()
        .then((meta) => {
          if (!destroyed && seq === loadSeq) {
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

      // Silently revalidate in background without clobbering active local edits or pending mutations.
      void session
        .getArticle(id)
        .then((fresh) => {
          if (
            destroyed ||
            seq !== loadSeq ||
            editingMarkdown ||
            session.hasPendingMutations(id)
          ) {
            return;
          }
          article = fresh;
        })
        .catch(() => {
          // Keep cached copy if background refresh fails.
        });
      return;
    }

    loading = true;
    try {
      const detail = await session.getArticle(id);
      if (destroyed || seq !== loadSeq) return;
      article = detail;
      actionError = null;
      loading = false;
      await restoreOrFocusAfterLoad(id);
    } catch (err) {
      if (destroyed || seq !== loadSeq) return;
      actionError = null;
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
    const unsubscribe = session.subscribe(() => {
      if (destroyed) return;
      const sync = session.getSyncState();
      pendingSyncCount = sync.pendingSyncCount;
      justSynced = sync.justSynced;

      const latestMeta = session.getCachedMeta();
      if (latestMeta) {
        themes = latestMeta.themes;
      }

      if (!loading && article && article.id === articleId) {
        const latestArticle = session.getCachedArticle(articleId);
        if (latestArticle) {
          article = latestArticle;
        } else {
          const latestSummary = session.getCachedArticleSummary(articleId);
          if (latestSummary) {
            article = {
              ...article,
              is_read: latestSummary.is_read,
              is_bookmarked: latestSummary.is_bookmarked,
              themes: latestSummary.themes,
              annotation_count: latestSummary.annotation_count,
            };
          }
        }
      }
    });

    const onScroll = () => {
      if (!article || scrollRestoredForId !== article.id) return;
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
      if (session.getSyncState().pendingSyncCount > 0) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    const onSelectionChange = () => {
      if (destroyed || !article || editingMarkdown || draft !== null || !articleBodyEl) {
        return;
      }
      if (!isTouchInteraction()) return;
      const resolved = resolveSelectionInArticle(
        articleBodyEl,
        typeof window !== "undefined" ? window.getSelection() : null,
        plainParagraphs
      );
      clearSelectionChangeTimer();
      if (!resolved) {
        pendingSelection = null;
        return;
      }
      selectionChangeTimer = setTimeout(() => {
        selectionChangeTimer = null;
        if (destroyed || !article || editingMarkdown || draft !== null) return;
        pendingSelection = resolved;
      }, SELECTION_DEBOUNCE_MS);
    };
    const onWindowKeydown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && mobileNotesOpen) {
        e.preventDefault();
        mobileNotesOpen = false;
      }
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("beforeunload", onBeforeUnload);
    window.addEventListener("keydown", onWindowKeydown);
    document.addEventListener("selectionchange", onSelectionChange);
    return () => {
      unsubscribe();
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("beforeunload", onBeforeUnload);
      window.removeEventListener("keydown", onWindowKeydown);
      document.removeEventListener("selectionchange", onSelectionChange);
    };
  });

  onDestroy(() => {
    destroyed = true;
    clearPulseTimer();
    clearSelectionTimer();
    cancelPendingSingleClick();
    clearSelectionChangeTimer();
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
    actionError = null;
    void session.toggleRead(targetId).then((res) => {
      if (!destroyed && articleId === targetId && !res.ok && !res.stale) {
        actionError = res.error ?? "Failed to update read status";
      }
    });
  }

  function handleBottomToggleRead() {
    if (!article) return;
    const wasRead = article.is_read;
    toggleRead();
    if (!wasRead) {
      onBack();
    }
  }

  function toggleBookmark() {
    if (!article) return;
    const targetId = article.id;
    actionError = null;
    void session.toggleBookmark(targetId, article).then((res) => {
      if (!destroyed && articleId === targetId && !res.ok && !res.stale) {
        actionError = res.error ?? "Failed to update bookmark";
      }
    });
  }

  function toggleArticleTheme(themeId: string) {
    if (!article) return;
    const targetId = article.id;
    actionError = null;
    void session.toggleArticleTheme(targetId, themeId).then((res) => {
      if (!destroyed && articleId === targetId && !res.ok && !res.stale) {
        actionError = res.error ?? "Failed to update themes";
      }
    });
  }

  async function handleConfirmDeleteArticle() {
    if (!article || busyToolbar) return;
    const targetId = article.id;
    busyToolbar = true;
    actionError = null;
    try {
      await session.deleteEditorial(targetId);
      if (!destroyed && articleId === targetId) {
        if (onDeleted) {
          onDeleted();
        } else {
          onBack();
        }
      }
    } catch (err) {
      if (!destroyed && articleId === targetId) {
        actionError = err instanceof Error ? err.message : "Failed to delete editorial";
        busyToolbar = false;
      }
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
    anchorRect: AnchorRect | null
  ) {
    if (!article) return;
    const bounds =
      mode === "sentence"
        ? findSentenceBounds(paraText, caretOffset, article.language)
        : findWordBounds(paraText, caretOffset, article.language);
    if (!bounds) return;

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
      anchorRect: anchorRect ?? toAnchorRect(undefined, pEl),
      infoNotice: null,
    };
  }

  function handleBodyPointerDown(e: PointerEvent) {
    lastPointerType = e.pointerType || "";
    hadSelectionOnPointerDown = hasNonCollapsedSelection() || pendingSelection !== null;
  }

  function handleBodyMouseDown(e: MouseEvent) {
    if (e.detail >= 2) {
      cancelPendingSingleClick();
      dismissRecentPlainClickDraft();
      return;
    }
    if (e.shiftKey) {
      e.preventDefault();
    }
  }

  function handleBodyDoubleClick() {
    cancelPendingSingleClick();
    dismissRecentPlainClickDraft();
  }

  function handleBodyMouseUp(e: MouseEvent) {
    if (e.detail >= 2 || e.ctrlKey || e.metaKey || e.shiftKey || !articleBodyEl) return;
    if (lastPointerType === "touch") return;

    const resolved = resolveSelectionInArticle(
      articleBodyEl,
      typeof window !== "undefined" ? window.getSelection() : null,
      plainParagraphs
    );
    if (!resolved) return;

    cancelPendingSingleClick();
    pendingSelection = null;
    plainClickDraftOpenedAt = 0;

    justHandledSelection = true;
    clearSelectionTimer();
    selectionTimer = setTimeout(() => {
      justHandledSelection = false;
    }, 50);

    popoverError = null;
    draft = {
      paragraphIndex: resolved.paragraphIndex,
      startOffset: resolved.startOffset,
      endOffset: resolved.endOffset,
      quoteText: resolved.quoteText,
      caretOffset: resolved.startOffset,
      mode: "range",
      canToggleWordSentence: false,
      initialNoteType: "argument_quote",
      anchorRect: resolved.anchorRect,
      infoNotice: resolved.clampedMultiParagraph
        ? `Highlights anchor to one paragraph — showing ¶${resolved.paragraphIndex + 1}.`
        : null,
    };
  }

  function handleParagraphClick(e: MouseEvent, paragraphIndex: number, paraText: string) {
    if (justHandledSelection) {
      justHandledSelection = false;
      return;
    }
    if (e.detail >= 2) {
      cancelPendingSingleClick();
      dismissRecentPlainClickDraft();
      return;
    }

    const isSentenceShortcut = e.ctrlKey || e.metaKey || e.shiftKey;
    if (!isSentenceShortcut && (hadSelectionOnPointerDown || hasNonCollapsedSelection())) {
      hadSelectionOnPointerDown = false;
      return;
    }
    hadSelectionOnPointerDown = false;

    const targetEl = e.target as HTMLElement | null;
    const markEl = targetEl?.closest?.("mark[data-annotation-id]");
    if (markEl && !isSentenceShortcut) {
      return;
    }

    const pEl = e.currentTarget as HTMLElement;
    const caretOffset = resolveCaretOffset(pEl, e);
    const anchorRect = toAnchorRect(
      e.clientX || e.clientY ? new DOMRect(e.clientX, e.clientY, 1, 18) : undefined,
      pEl
    );

    if (isSentenceShortcut) {
      e.preventDefault();
      cancelPendingSingleClick();
      pendingSelection = null;
      plainClickDraftOpenedAt = 0;
      openWordOrSentencePopover(pEl, paragraphIndex, paraText, caretOffset, "sentence", anchorRect);
      return;
    }

    pendingSelection = null;
    if (lastPointerType === "touch") {
      plainClickDraftOpenedAt = 0;
      openWordOrSentencePopover(pEl, paragraphIndex, paraText, caretOffset, "word", anchorRect);
      return;
    }

    cancelPendingSingleClick();
    singleClickTimer = setTimeout(() => {
      singleClickTimer = null;
      if (destroyed || !article || editingMarkdown || hasNonCollapsedSelection()) return;
      openWordOrSentencePopover(pEl, paragraphIndex, paraText, caretOffset, "word", anchorRect);
      plainClickDraftOpenedAt = Date.now();
    }, SINGLE_CLICK_DELAY_MS);
  }

  function handleMarkClick(e: MouseEvent, ann: EditorialAnnotation) {
    if (hasNonCollapsedSelection()) return;
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.detail >= 2) return;
    cancelPendingSingleClick();
    e.stopPropagation();
    draft = null;
    pendingSelection = null;
    plainClickDraftOpenedAt = 0;
    activeAnnotationId = ann.id;
    if (typeof window !== "undefined" && window.innerWidth <= 960) {
      mobileNotesOpen = true;
      void tick().then(() => {
        sidebarColumnEl?.querySelector(".note-card.active")?.scrollIntoView?.({
          block: "nearest",
        });
      });
    }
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
    pendingSelection = null;
    mobileNotesOpen = false;
    plainClickDraftOpenedAt = 0;
    cancelPendingSingleClick();
    clearSelectionChangeTimer();
    actionError = null;
  }

  function updateMarkdownTextarea(edit: TextEditResult) {
    const el = editTextareaEl;
    if (!el) return;
    const prevScrollTop = el.scrollTop;
    const prevScrollLeft = el.scrollLeft;
    const hasWindow = typeof window !== "undefined";
    const prevWinX = hasWindow ? window.scrollX : 0;
    const prevWinY = hasWindow ? window.scrollY : 0;

    if (typeof el.setRangeText === "function") {
      el.setRangeText(edit.replacement, edit.replaceStart, edit.replaceEnd, "preserve");
    }
    editBody = edit.value;

    const restorePosition = () => {
      if (!editTextareaEl) return;
      editTextareaEl.focus({ preventScroll: true });
      editTextareaEl.setSelectionRange(edit.nextSelStart, edit.nextSelEnd);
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
    updateMarkdownTextarea(applyWrapFormatEdit(editBody, start, end, marker));
  }

  function applyLinePrefix(prefix: string) {
    if (!editTextareaEl) return;
    const pos = editTextareaEl.selectionStart ?? 0;
    updateMarkdownTextarea(applyLinePrefixEdit(editBody, pos, prefix));
  }

  let previewBlocks = $derived(
    splitIntoEditorialParagraphs(editBody).map((b) => segmentFormattedParagraph(b, []))
  );

  function handleSaveMarkdown(e: SubmitEvent) {
    e.preventDefault();
    if (!article) return;
    const nextTitle = normalizeEditorialParagraph(editTitle);
    const nextBody = editBody.trim();
    if (!nextTitle || !nextBody) {
      actionError = "Title and body cannot be empty.";
      return;
    }
    if (splitIntoEditorialParagraphs(nextBody).length === 0) {
      actionError = "Body cannot be empty.";
      return;
    }

    const targetId = article.id;
    editingMarkdown = false;
    actionError = null;

    void session
      .saveEditorialMarkdown(targetId, {
        title: nextTitle,
        body_markdown: nextBody,
      })
      .then((res) => {
        if (!destroyed && articleId === targetId && !res.ok) {
          actionError = res.error ?? "Failed to save edited article";
        }
      });
  }

  function handleSwitchScope(nextScope: "word" | "sentence" | "paragraph") {
    if (!draft || !article) return;
    const paraText = parseMarkdownBlock(article.paragraphs[draft.paragraphIndex] ?? "").plainText;
    const bounds =
      nextScope === "paragraph"
        ? findParagraphBounds(paraText)
        : nextScope === "sentence"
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

  function openPendingSelectionComposer() {
    if (!pendingSelection) return;
    const sel = pendingSelection;
    pendingSelection = null;
    plainClickDraftOpenedAt = 0;
    popoverError = null;
    draft = {
      paragraphIndex: sel.paragraphIndex,
      startOffset: sel.startOffset,
      endOffset: sel.endOffset,
      quoteText: sel.quoteText,
      caretOffset: sel.startOffset,
      mode: "range",
      canToggleWordSentence: false,
      initialNoteType: "argument_quote",
      anchorRect: sel.anchorRect,
      infoNotice: sel.clampedMultiParagraph
        ? `Highlights anchor to one paragraph — showing ¶${sel.paragraphIndex + 1}.`
        : null,
    };
  }

  function quickHighlightPendingSelection() {
    if (!article || !pendingSelection) return;
    const targetArticleId = article.id;
    const sel = pendingSelection;
    const handle = session.createAnnotation({
      article_id: targetArticleId,
      paragraph_index: sel.paragraphIndex,
      start_offset: sel.startOffset,
      end_offset: sel.endOffset,
      quote_text: sel.quoteText,
      note_type: "argument_quote",
      theme_id: article.themes[0] ?? null,
      note_body: "",
    });

    activeAnnotationId = handle.tempId;
    popoverError = null;
    actionError = null;
    pendingSelection = null;
    window.getSelection()?.removeAllRanges?.();

    void handle.promise.then((res) => {
      if (destroyed) return;
      if (res.ok && res.data && !res.cancelled) {
        if (articleId === targetArticleId && activeAnnotationId === handle.tempId) {
          activeAnnotationId = res.data.id;
        }
      } else if (!res.ok) {
        if (articleId === targetArticleId && activeAnnotationId === handle.tempId) {
          activeAnnotationId = null;
        }
        if (articleId === targetArticleId) {
          actionError = res.error ?? "Could not save highlight";
        }
      }
    });
  }

  function dismissPendingSelection() {
    pendingSelection = null;
    window.getSelection()?.removeAllRanges?.();
  }

  function countWords(text: string): number {
    const trimmed = text.trim();
    return trimmed ? trimmed.split(/\s+/).length : 0;
  }

  function handleSavePopover(payload: {
    note_type: NoteType;
    theme_id: string | null;
    note_body: string;
  }) {
    if (!article || !draft) return;
    const targetArticleId = article.id;
    const handle = session.createAnnotation({
      article_id: targetArticleId,
      paragraph_index: draft.paragraphIndex,
      start_offset: draft.startOffset,
      end_offset: draft.endOffset,
      quote_text: draft.quoteText,
      note_type: payload.note_type,
      theme_id: payload.theme_id,
      note_body: payload.note_body,
    });

    activeAnnotationId = handle.tempId;
    popoverError = null;
    actionError = null;
    draft = null;
    window.getSelection()?.removeAllRanges?.();

    void handle.promise.then((res) => {
      if (destroyed) return;
      if (res.ok && res.data && !res.cancelled) {
        if (articleId === targetArticleId && activeAnnotationId === handle.tempId) {
          activeAnnotationId = res.data.id;
        }
      } else if (!res.ok) {
        if (articleId === targetArticleId && activeAnnotationId === handle.tempId) {
          activeAnnotationId = null;
        }
        if (articleId === targetArticleId) {
          actionError = res.error ?? "Could not save highlight";
        }
      }
    });
  }

  function handleUpdateAnnotation(id: string, input: UpdateAnnotationInput) {
    if (!article) return;
    const targetArticleId = article.id;
    actionError = null;
    void session.updateAnnotation(targetArticleId, id, input).then((res) => {
      if (!destroyed && articleId === targetArticleId && !res.ok) {
        actionError = res.error ?? "Could not update highlight";
      }
    });
  }

  function handleDeleteAnnotation(id: string) {
    if (!article) return;
    const targetArticleId = article.id;
    const wasActive = activeAnnotationId === id;
    if (wasActive) {
      activeAnnotationId = null;
    }
    actionError = null;

    void session.deleteAnnotation(targetArticleId, id).then((res) => {
      if (!destroyed && articleId === targetArticleId && !res.ok) {
        if (wasActive) {
          activeAnnotationId = id;
        }
        actionError = res.error ?? "Could not delete highlight";
      }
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
    return formatBstDateTime(iso, "en") || iso;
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

        {#if canEditArticle}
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
              Themes ({article.themes.length})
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
        {/if}
      </div>
    </div>

    {#if canEditArticle && editingThemes && themes.length > 0}
      <div class="theme-editor-bar" role="group" aria-label="Edit article themes">
        <span class="theme-editor-label">Tag Themes:</span>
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
        <span class="hint-desktop">
          Click a word for vocabulary, Ctrl+click (or ⌘/Shift+click) a sentence, or drag-select any
          passage. Double-click stays free for dictionary extensions.
        </span>
        <span class="hint-mobile">
          Tap any word to annotate (switch Word, Sentence, or Paragraph), or select text and tap
          Add Note.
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
            <div class="bcs-grade-card" aria-label="Editorial Evaluation Summary">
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
                  onclick={() => (editingMarkdown = false)}
                >
                  Cancel
                </button>
                <button type="submit" class="tool-btn save-md-btn">
                  Save Changes
                </button>
              </div>
            </div>
          </form>
        {:else}
          <!-- svelte-ignore a11y_no_static_element_interactions -->
          <div
            bind:this={articleBodyEl}
            class="article-body"
            class:sans-body={readerFont === "sans"}
            onpointerdown={handleBodyPointerDown}
            onmousedown={handleBodyMouseDown}
            onmouseup={handleBodyMouseUp}
            ondblclick={handleBodyDoubleClick}
          >
            {#each article.paragraphs as para, pIdx (pIdx)}
              {@const pAnns = annotationsByParagraph.get(pIdx) ?? []}
              {@const parsed = segmentFormattedParagraph(para, pAnns)}
              {#if parsed.blockType === "h1"}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <h2
                  class="reader-block md-h1"
                  data-paragraph-index={pIdx}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</h2>
              {:else if parsed.blockType === "h2"}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <h3
                  class="reader-block md-h2"
                  data-paragraph-index={pIdx}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</h3>
              {:else if parsed.blockType === "h3"}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <h4
                  class="reader-block md-h3"
                  data-paragraph-index={pIdx}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</h4>
              {:else if parsed.blockType === "quote"}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <blockquote
                  class="reader-block md-quote"
                  data-paragraph-index={pIdx}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</blockquote>
              {:else if parsed.blockType === "bullet"}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <p
                  class="reader-block md-bullet"
                  data-paragraph-index={pIdx}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</p>
              {:else}
                <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <p
                  class="reader-block reader-para"
                  data-paragraph-index={pIdx}
                  onclick={(e) => handleParagraphClick(e, pIdx, parsed.plainText)}
                >{@render renderSegments(parsed.segments)}</p>
              {/if}
            {/each}
          </div>

          <footer class="article-footer" aria-label="Article reading actions">
            <button
              type="button"
              class="footer-btn"
              class:primary={!article.is_read}
              class:active={article.is_read}
              disabled={busyToolbar}
              onclick={handleBottomToggleRead}
            >
              {article.is_read ? "✓ Read (Mark Unread)" : "Mark as Read"}
            </button>

            <button
              type="button"
              class="footer-btn secondary"
              onclick={onBack}
            >
              Explore Other Articles
            </button>
          </footer>
        {/if}
      </article>

      {#if mobileNotesOpen}
        <div
          class="mobile-sheet-backdrop"
          aria-hidden="true"
          onclick={() => (mobileNotesOpen = false)}
        ></div>
      {/if}

      <div
        bind:this={sidebarColumnEl}
        class="sidebar-column"
        class:mobile-sheet-open={mobileNotesOpen}
      >
        <div class="mobile-sheet-header">
          <span class="mobile-sheet-title">Notes & Highlights</span>
          <button
            type="button"
            class="mobile-sheet-close"
            aria-label="Close notes drawer"
            onclick={() => (mobileNotesOpen = false)}
          >
            Close
          </button>
        </div>
        {#if !isAuthenticated}
          <div class="visitor-notes-prompt">
            <span>Notes are saved locally in this browser.</span>
            <button type="button" class="visitor-sync-link" onclick={() => onOpenAuth("signup")}>
              Sign up to sync
            </button>
          </div>
        {/if}
        <NotesSidebar
          annotations={article.annotations}
          {themes}
          {activeAnnotationId}
          onSelectAnnotation={(id) => {
            mobileNotesOpen = false;
            void focusAndScrollToAnnotation(id);
          }}
          onUpdateAnnotation={handleUpdateAnnotation}
          onDeleteAnnotation={handleDeleteAnnotation}
        />
      </div>
    </div>

    {#if pendingSelection && !draft && !editingMarkdown}
      {@const wordCount = countWords(pendingSelection.quoteText)}
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <div
        class="selection-action-bar"
        role="region"
        aria-label="Selection actions"
        onmousedown={(e) => e.preventDefault()}
      >
        <div class="selection-bar-meta">
          <span class="selection-bar-count">
            {wordCount} {wordCount === 1 ? "word" : "words"}{#if pendingSelection.clampedMultiParagraph} · ¶{pendingSelection.paragraphIndex + 1}{/if}
          </span>
          <span class="selection-bar-preview">{pendingSelection.quoteText}</span>
        </div>
        <div class="selection-bar-actions">
          <button
            type="button"
            class="sel-btn secondary"
            onclick={quickHighlightPendingSelection}
          >
            Highlight
          </button>
          <button
            type="button"
            class="sel-btn primary"
            onclick={openPendingSelectionComposer}
          >
            Add Note
          </button>
          <button
            type="button"
            class="sel-btn dismiss"
            aria-label="Dismiss selection actions"
            onclick={dismissPendingSelection}
          >
            ×
          </button>
        </div>
      </div>
    {/if}

    {#if !editingMarkdown && !draft && !pendingSelection && !mobileNotesOpen}
      <button
        type="button"
        class="mobile-notes-fab"
        aria-label="Open notes and highlights"
        onclick={() => (mobileNotesOpen = true)}
      >
        Notes ({article.annotations.length})
      </button>
    {/if}

    <AnnotationPopover
      open={draft !== null}
      anchorRect={draft?.anchorRect ?? null}
      quoteText={draft?.quoteText ?? ""}
      mode={draft?.mode ?? "word"}
      canToggleWordSentence={draft?.canToggleWordSentence ?? false}
      initialNoteType={draft?.initialNoteType ?? "vocabulary"}
      initialThemeId={article.themes[0] ?? null}
      {themes}
      error={popoverError}
      infoNotice={draft?.infoNotice ?? null}
      onSwitchScope={handleSwitchScope}
      onSave={handleSavePopover}
      onClose={() => {
        draft = null;
        popoverError = null;
        plainClickDraftOpenedAt = 0;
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

  .hint-mobile {
    display: none;
  }

  @media (pointer: coarse), (max-width: 640px) {
    .hint-desktop {
      display: none;
    }

    .hint-mobile {
      display: inline;
    }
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

  .article-footer {
    margin-top: 28px;
    padding-top: 20px;
    border-top: 1px solid var(--border);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }

  .footer-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    padding: 8px 16px;
    border-radius: 7px;
    border: 1px solid var(--border);
    background: var(--bg);
    color: var(--ink);
    font-size: 0.88rem;
    font-weight: 600;
    cursor: pointer;
  }

  .footer-btn:hover:not(:disabled) {
    border-color: var(--brand);
    color: var(--brand);
  }

  .footer-btn.primary {
    background: var(--brand);
    border-color: var(--brand);
    color: #ffffff;
  }

  .footer-btn.primary:hover:not(:disabled) {
    filter: brightness(1.06);
    color: #ffffff;
  }

  .footer-btn.active {
    background: var(--brand-soft);
    border-color: var(--brand);
    color: var(--brand);
  }

  .footer-btn:disabled {
    opacity: 0.68;
    cursor: progress;
  }

  .sidebar-column {
    position: sticky;
    top: 16px;
    max-height: calc(100vh - 32px);
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .visitor-notes-prompt {
    padding: 9px 12px;
    border: 1px solid var(--brand);
    border-radius: 8px;
    background: var(--brand-soft);
    font-size: 0.82rem;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 6px;
  }

  .visitor-sync-link {
    border: none;
    background: transparent;
    padding: 0;
    color: var(--brand);
    font-weight: 700;
    font-size: 0.82rem;
    text-decoration: underline;
    cursor: pointer;
  }

  .mobile-sheet-backdrop,
  .mobile-sheet-header,
  .mobile-notes-fab {
    display: none;
  }

  .selection-action-bar {
    position: fixed;
    left: 50%;
    transform: translateX(-50%);
    bottom: max(12px, env(safe-area-inset-bottom));
    z-index: 55;
    width: min(520px, calc(100vw - 20px));
    background: var(--surface);
    color: var(--ink);
    border: 1px solid var(--border);
    border-radius: 12px;
    box-shadow: 0 12px 32px rgba(15, 20, 18, 0.24);
    padding: 10px 12px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }

  .selection-bar-meta {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .selection-bar-count {
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--brand);
  }

  .selection-bar-preview {
    font-size: 0.82rem;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .selection-bar-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
  }

  .sel-btn {
    min-height: 38px;
    padding: 6px 12px;
    border-radius: 8px;
    font-size: 0.82rem;
    font-weight: 600;
    cursor: pointer;
    border: 1px solid var(--border);
    background: var(--surface-muted);
    color: var(--ink);
  }

  .sel-btn.primary {
    background: var(--brand);
    border-color: var(--brand);
    color: #ffffff;
  }

  .sel-btn.dismiss {
    width: 34px;
    padding: 0;
    font-size: 1.05rem;
    line-height: 1;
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

    .mobile-notes-fab {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      position: fixed;
      right: 16px;
      bottom: max(16px, env(safe-area-inset-bottom));
      z-index: 50;
      min-height: 44px;
      padding: 0 16px;
      border-radius: 999px;
      border: 1px solid var(--brand);
      background: var(--brand);
      color: #ffffff;
      font-size: 0.86rem;
      font-weight: 700;
      box-shadow: 0 8px 24px rgba(15, 20, 18, 0.24);
      cursor: pointer;
    }

    .mobile-sheet-backdrop {
      display: block;
      position: fixed;
      inset: 0;
      z-index: 57;
      background: rgba(15, 20, 18, 0.4);
    }

    .sidebar-column.mobile-sheet-open {
      position: fixed;
      left: 0;
      right: 0;
      bottom: 0;
      top: auto;
      z-index: 58;
      max-height: 82dvh;
      overflow-y: auto;
      padding: 12px 14px max(16px, env(safe-area-inset-bottom));
      border-radius: 16px 16px 0 0;
      background: var(--bg);
      border-top: 1px solid var(--border);
      box-shadow: 0 -10px 30px rgba(15, 20, 18, 0.25);
    }

    .sidebar-column.mobile-sheet-open .mobile-sheet-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding-bottom: 6px;
      border-bottom: 1px solid var(--border);
    }

    .mobile-sheet-title {
      font-family: var(--font-serif);
      font-size: 1rem;
      font-weight: 700;
    }

    .mobile-sheet-close {
      min-height: 36px;
      padding: 4px 12px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: var(--surface);
      font-size: 0.82rem;
      font-weight: 600;
      cursor: pointer;
    }
  }
</style>
