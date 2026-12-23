import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../src/App.svelte";
import EditorialReader from "../src/components/editorials/EditorialReader.svelte";
import EssayNotebook from "../src/components/editorials/EssayNotebook.svelte";
import ImportEditorialModal from "../src/components/editorials/ImportEditorialModal.svelte";
import { resetAuthState } from "../src/lib/auth";
import {
  clearEditorialCaches,
  createInMemoryEditorialTransport,
  resetEditorialSession,
  setEditorialTransport,
} from "../src/lib/editorialSession";
import type {
  EditorialAnnotation,
  EditorialArticleDetail,
  ImportUrlPreview,
} from "../src/lib/editorialTypes";
import {
  makeArticle,
  makeArticles,
  makeMeta,
  stubShellFetch,
} from "./editorialFixtures";

describe("BCS Editorial Reader & Essay Notebook integration", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    resetAuthState();
    clearEditorialCaches();
    resetEditorialSession();
    localStorage.clear();
    sessionStorage.clear();
    if (typeof window !== "undefined") {
      window.history.replaceState(null, "", "#");
    }
  });

  it("shows static-mode notice in BCS Editorials and Essay Notebook when /api/status 404s", async () => {
    stubShellFetch({ localMode: false });
    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    expect(screen.getByText(/requires local mode/i)).toBeTruthy();
    expect(screen.getByText(/bdnews serve/i)).toBeTruthy();

    await fireEvent.click(screen.getByRole("tab", { name: "Essay Notebook" }));
    expect(screen.getByText(/Essay Notebook requires local mode/i)).toBeTruthy();
  });

  it("switches workspaces, opens EditorialReader, creates via word/sentence toggle, edits & deletes notes", async () => {
    stubShellFetch({ localMode: true });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: makeArticles(),
    });
    setEditorialTransport(transport);

    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    // Switch to BCS Editorials
    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("Restoring Credibility in Banking Governance")).toBeTruthy();
    });

    // Open EditorialReader
    await fireEvent.click(screen.getByText("Restoring Credibility in Banking Governance"));
    await waitFor(() => {
      expect(
        screen.getByText(/Resilient banking oversight requires independent supervision/i)
      ).toBeTruthy();
    });

    // Wide layout active in EditorialReader
    expect(document.querySelector(".page-shell.wide")).toBeTruthy();

    // Existing highlight rendered as <mark> without raw HTML injection
    const existingMark = document.querySelector('mark[data-annotation-id="ann_1"]');
    expect(existingMark?.textContent).toBe("9.8 percent");

    // Click plain text in paragraph 0 -> opens Word mode, switch to Sentence, save
    const para0 = document.querySelector('p[data-paragraph-index="0"]') as HTMLElement;
    await fireEvent.click(para0);

    const popover = await screen.findByLabelText("Create editorial annotation");
    expect(within(popover).getByRole("button", { name: "Word" })).toBeTruthy();
    expect(within(popover).getByText("Resilient")).toBeTruthy();

    // Toggle [Word | Sentence]
    await fireEvent.click(within(popover).getByRole("button", { name: "Sentence" }));
    expect(
      within(popover).getByText(
        "Resilient banking oversight requires independent supervision and transparent asset quality reviews."
      )
    ).toBeTruthy();

    const textarea = within(popover).getByPlaceholderText(/Meaning, context/i);
    await fireEvent.input(textarea, {
      target: { value: "Core governance thesis for banking reform." },
    });
    await fireEvent.click(within(popover).getByRole("button", { name: "Save Note" }));

    await waitFor(() => {
      expect(screen.getByText("Core governance thesis for banking reform.")).toBeTruthy();
    });

    expect(transport.getCalls("createAnnotation")).toHaveLength(1);

    // Edit the existing note in NotesSidebar
    const sidebar = screen.getByLabelText("Editorial notes and highlights");
    const editButtons = within(sidebar).getAllByRole("button", { name: "Edit" });
    await fireEvent.click(editButtons[0]);

    const editTextarea = sidebar.querySelector("textarea") as HTMLTextAreaElement;
    await fireEvent.input(editTextarea, {
      target: { value: "Updated governance takeaway." },
    });
    await fireEvent.click(within(sidebar).getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(within(sidebar).getByText("Updated governance takeaway.")).toBeTruthy();
    });

    // Delete the second note in NotesSidebar
    const deleteButtons = within(sidebar).getAllByRole("button", { name: "Delete" });
    await fireEvent.click(deleteButtons[1]);
    await fireEvent.click(within(sidebar).getByRole("button", { name: "Confirm" }));

    await waitFor(() => {
      expect(
        within(sidebar).queryByText("Key urban inflation figure for BCS economics essay.")
      ).toBeNull();
    });
  });

  it("supports drag-select range annotation and manual paste import modal flow", async () => {
    stubShellFetch({ localMode: true });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: makeArticles(),
    });
    setEditorialTransport(transport);

    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("Restoring Credibility in Banking Governance")).toBeTruthy();
    });

    // Open ImportEditorialModal and paste a manual editorial
    await fireEvent.click(screen.getByRole("button", { name: "+ Paste / Import" }));
    const dialog = document.querySelector("dialog") as HTMLDialogElement;
    expect(dialog.hasAttribute("open")).toBe(true);

    await fireEvent.input(within(dialog).getByPlaceholderText(/Reforming Bangladesh/i), {
      target: { value: "Climate Adaptation Finance Priorities" },
    });
    await fireEvent.input(within(dialog).getByPlaceholderText(/The Daily Star/i), {
      target: { value: "Dhaka Tribune" },
    });
    await fireEvent.input(within(dialog).getByPlaceholderText(/Paste editorial text/i), {
      target: {
        value:
          "Bangladesh requires predictable adaptation grants rather than debt-heavy climate loans.",
      },
    });
    await fireEvent.click(within(dialog).getByRole("button", { name: "Save Editorial" }));

    // Opens newly pasted editorial in EditorialReader
    await waitFor(() => {
      expect(screen.getByText("Climate Adaptation Finance Priorities")).toBeTruthy();
    });

    // Drag-select a substring within paragraph 0
    const para0 = document.querySelector('p[data-paragraph-index="0"]') as HTMLElement;
    const walker = document.createTreeWalker(para0, NodeFilter.SHOW_TEXT);
    let textNode: Text | null = null;
    let cur = walker.nextNode();
    while (cur) {
      if (cur.nodeValue?.includes("adaptation grants")) {
        textNode = cur as Text;
        break;
      }
      cur = walker.nextNode();
    }
    expect(textNode).toBeTruthy();
    const startIdx = textNode!.nodeValue!.indexOf("adaptation grants");
    const range = document.createRange();
    range.setStart(textNode!, startIdx);
    range.setEnd(textNode!, startIdx + "adaptation grants".length);
    const sel = window.getSelection();
    sel?.removeAllRanges();
    sel?.addRange(range);

    await fireEvent.mouseUp(para0);
    const popover = await screen.findByLabelText("Create editorial annotation");
    expect(within(popover).getByText("Selection")).toBeTruthy();
    expect(within(popover).getByText("adaptation grants")).toBeTruthy();

    await fireEvent.click(within(popover).getByRole("button", { name: "Save Highlight" }));
    await waitFor(() => {
      const mark = document.querySelector('p[data-paragraph-index="0"] mark');
      expect(mark?.textContent).toBe("adaptation grants");
    });
  });

  it("filters EssayNotebook, builds Markdown export URL, and jumps to highlighted EditorialReader", async () => {
    stubShellFetch({ localMode: true });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: makeArticles(),
    });
    setEditorialTransport(transport);

    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Essay Notebook" }));
    await waitFor(() => {
      expect(screen.getByText("9.8 percent")).toBeTruthy();
      expect(screen.getByText("Key urban inflation figure for BCS economics essay.")).toBeTruthy();
    });

    // Filter by Note Type and Search query, verify Export Markdown URL updates
    const typeSelect = screen.getByLabelText("Filter by Note Type");
    await fireEvent.change(typeSelect, { target: { value: "data_stat" } });

    const searchInput = screen.getByPlaceholderText(/Search quotes, notes/i);
    await fireEvent.input(searchInput, { target: { value: "inflation" } });

    await waitFor(() => {
      const exportBtn = screen.getByRole("button", {
        name: /Export Markdown/i,
      }) as HTMLButtonElement;
      expect(exportBtn.getAttribute("data-export-url")).toBe(
        "./api/annotations/export.md?note_type=data_stat&q=inflation"
      );
    });

    // Click source citation to jump into EditorialReader and pulse highlight
    await fireEvent.click(screen.getByText("Restoring Credibility in Banking Governance"));
    await waitFor(() => {
      const mark = document.querySelector('mark[data-annotation-id="ann_1"]');
      expect(mark).toBeTruthy();
      expect(mark?.classList.contains("pulse")).toBe(true);
    });
  });

  it("distinguishes empty unsynced archive from active filter zero-match state", async () => {
    stubShellFetch({ localMode: true });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [],
    });
    setEditorialTransport(transport);

    render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("No editorials fetched yet.")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("button", { name: "Bangladesh" }));
    await waitFor(() => {
      expect(screen.getByText("No editorials match the current filters.")).toBeTruthy();
      expect(screen.getByRole("button", { name: "Reset Filters" })).toBeTruthy();
    });
  });

  it("displays priority marks, filters by tier/paper, triggers Deep Grade, and renders Reader Evaluation Card", async () => {
    stubShellFetch({ localMode: true });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: makeArticles(),
    });
    setEditorialTransport(transport);

    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText(/Must Read · 86\/100/)).toBeTruthy();
      expect(
        screen.getByText("Strong empirical analysis of Bangladesh banking NPLs and monetary policy.")
      ).toBeTruthy();
    });

    // Read Later toggle
    await fireEvent.click(screen.getByRole("button", { name: "Save for Read Later" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Remove from Read Later" })).toBeTruthy();
    });

    // Trigger Deep Grade with AI
    const gradeBtn = screen.getByRole("button", { name: /Deep Grade with AI \(1\)/i });
    await fireEvent.click(gradeBtn);
    await waitFor(() => {
      expect(transport.getCalls("triggerGrading")).toHaveLength(1);
    });

    // Open EditorialReader and verify Editorial Evaluation Summary card
    await fireEvent.click(screen.getByText("Restoring Credibility in Banking Governance"));
    const evalCard = await screen.findByLabelText("Editorial Evaluation Summary");
    expect(within(evalCard).getByText(/Must Read · 86\/100/)).toBeTruthy();
    expect(within(evalCard).getByText(/BD 92 · Global 54/)).toBeTruthy();
  });

  it("retains open editorial, serif font, and font size across page refresh, and supports Markdown rendering + editing", async () => {
    stubShellFetch({ localMode: true });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: makeArticles(),
    });
    setEditorialTransport(transport);

    const firstRender = render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("Restoring Credibility in Banking Governance")).toBeTruthy();
    });
    await fireEvent.click(screen.getByText("Restoring Credibility in Banking Governance"));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Serif" }).getAttribute("aria-pressed")).toBe("true");
    });

    // Increase font size and verify localStorage persistence
    await fireEvent.click(screen.getByRole("button", { name: "Increase font size" }));
    expect(localStorage.getItem("bdnews-reader-font-size")).toBe("1.23");

    // Simulate full page refresh by unmounting and remounting App
    firstRender.unmount();
    render(App);

    await waitFor(() => {
      expect(screen.getByLabelText("Editorial Evaluation Summary")).toBeTruthy();
      expect(screen.getByRole("button", { name: "Serif" }).getAttribute("aria-pressed")).toBe("true");
    });
    const canvas = document.querySelector(".reading-canvas") as HTMLElement;
    expect(canvas.style.getPropertyValue("--reader-font-size")).toBe("1.23rem");

    // Edit Markdown: add a heading and bold emphasis
    await fireEvent.click(screen.getByRole("button", { name: "Edit Markdown" }));
    const mdTextarea = screen.getByLabelText("Article Markdown body") as HTMLTextAreaElement;
    await fireEvent.input(mdTextarea, {
      target: {
        value:
          "## Banking Priorities\n\nResilient **banking** oversight requires independent supervision.",
      },
    });
    await fireEvent.click(screen.getByRole("button", { name: "Save Changes" }));

    await waitFor(() => {
      const h3 = document.querySelector("h3.md-h2");
      expect(h3?.textContent).toBe("Banking Priorities");
      const strong = document.querySelector(".article-body strong");
      expect(strong?.textContent).toBe("banking");
    });

    expect(
      transport
        .getCalls("updateEditorial")
        .some(
          (call) =>
            call.args[0] === "ed_1" &&
            typeof (call.args[1] as { body_markdown?: string }).body_markdown === "string"
        )
    ).toBe(true);
  });

  it("preserves Markdown textarea scroll position when formatting buttons like H1 and Bold are clicked", async () => {
    stubShellFetch({ localMode: true });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: makeArticles(),
    });
    setEditorialTransport(transport);

    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("Restoring Credibility in Banking Governance")).toBeTruthy();
    });
    await fireEvent.click(screen.getByText("Restoring Credibility in Banking Governance"));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Edit Markdown" })).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("button", { name: "Edit Markdown" }));
    const mdTextarea = screen.getByLabelText("Article Markdown body") as HTMLTextAreaElement;

    const sampleBody = "First heading line\n\nSecond paragraph with focus word.";
    await fireEvent.input(mdTextarea, { target: { value: sampleBody } });

    // Simulate scrolled editor & caret at position 0 (edge case)
    mdTextarea.scrollTop = 240;
    mdTextarea.setSelectionRange(0, 0);

    await fireEvent.click(screen.getByRole("button", { name: "H1" }));
    await waitFor(() => {
      expect(mdTextarea.value).toBe("# First heading line\n\nSecond paragraph with focus word.");
    });
    expect(mdTextarea.scrollTop).toBe(240);

    // Clicking H1 again on mid-line toggles `# ` off while preserving scrollTop
    mdTextarea.scrollTop = 240;
    mdTextarea.setSelectionRange(5, 5);
    await fireEvent.click(screen.getByRole("button", { name: "H1" }));
    await waitFor(() => {
      expect(mdTextarea.value).toBe("First heading line\n\nSecond paragraph with focus word.");
    });
    expect(mdTextarea.scrollTop).toBe(240);

    // Selecting a word and clicking B wraps it while preserving scrollTop
    const wordStart = mdTextarea.value.indexOf("focus");
    mdTextarea.scrollTop = 240;
    mdTextarea.setSelectionRange(wordStart, wordStart + "focus".length);
    await fireEvent.click(screen.getByRole("button", { name: "B" }));
    await waitFor(() => {
      expect(mdTextarea.value).toBe(
        "First heading line\n\nSecond paragraph with **focus** word."
      );
    });
    expect(mdTextarea.scrollTop).toBe(240);
  });

  it("applies optimistic highlights, in-flight delete reconciliation, bookmark rollback, and hover prefetch", async () => {
    stubShellFetch({ localMode: true });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: makeArticles(),
    });
    setEditorialTransport(transport);

    const deferredBookmark = transport.deferNext("updateEditorial");
    const deferredCreate = transport.deferNext<EditorialAnnotation>("createAnnotation");

    render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("Restoring Credibility in Banking Governance")).toBeTruthy();
    });

    // 1. Hovering prefetches detail before click
    const card = document.querySelector(".editorial-card") as HTMLElement;
    await fireEvent.mouseEnter(card);
    await waitFor(() => {
      expect(transport.getCalls("getEditorial").length).toBeGreaterThanOrEqual(1);
    });

    // Click opens instantly from cache
    await fireEvent.click(screen.getByText("Restoring Credibility in Banking Governance"));
    await waitFor(() => {
      expect(
        screen.getByText(/Resilient banking oversight requires independent supervision/i)
      ).toBeTruthy();
    });

    // 2. Bookmark toggles optimistically, then rolls back cleanly if PATCH fails
    const bookmarkBtn = screen.getByRole("button", { name: /Read Later/i });
    await fireEvent.click(bookmarkBtn);
    expect(bookmarkBtn.getAttribute("aria-pressed")).toBe("true");
    expect(bookmarkBtn.textContent).toContain("Saved for Later");

    await deferredBookmark.waitUntilCalled();
    deferredBookmark.reject(new Error("Network offline"));
    await waitFor(() => {
      expect(bookmarkBtn.getAttribute("aria-pressed")).toBe("false");
      expect(screen.getByRole("alert").textContent).toContain("Network offline");
    });

    // 3. Highlighting creates optimistically BEFORE POST resolves, and deleting in-flight cleans up on resolve
    const para0 = document.querySelector('p[data-paragraph-index="0"]') as HTMLElement;
    await fireEvent.click(para0);
    const popover = await screen.findByLabelText("Create editorial annotation");
    const textarea = within(popover).getByPlaceholderText(/Meaning, context/i);
    await fireEvent.input(textarea, {
      target: { value: "Optimistic banking note before server responds." },
    });
    await fireEvent.click(within(popover).getByRole("button", { name: "Save Note" }));

    // Immediately visible in DOM + Syncing pill shown while POST is still pending!
    expect(screen.queryByLabelText("Create editorial annotation")).toBeNull();
    expect(screen.getByText("Optimistic banking note before server responds.")).toBeTruthy();
    expect(screen.getByText(/Syncing/)).toBeTruthy();

    // Delete that optimistic note BEFORE createAnnotation resolves
    const sidebar = screen.getByLabelText("Editorial notes and highlights");
    const deleteButtons = within(sidebar).getAllByRole("button", { name: "Delete" });
    await fireEvent.click(deleteButtons[0]);
    await fireEvent.click(within(sidebar).getByRole("button", { name: "Confirm" }));

    expect(within(sidebar).queryByText("Optimistic banking note before server responds.")).toBeNull();
    expect(transport.getCalls("deleteAnnotation")).toEqual([]);

    // Now resolve the delayed createAnnotation -> session must automatically delete the real server ID!
    await deferredCreate.waitUntilCalled();
    deferredCreate.resolve({
      id: "ann_deferred_99",
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      theme_id: "economy_development",
      note_body: "Optimistic banking note before server responds.",
      created_at: "2026-12-04T10:00:00Z",
      updated_at: "2026-12-04T10:00:00Z",
    });

    await waitFor(() => {
      const deleteCalls = transport.getCalls("deleteAnnotation");
      expect(deleteCalls.some((c) => c.args[0] === "ann_deferred_99")).toBe(true);
    });
  });

  it("fixes EssayNotebook filtered delete annotation_count overwrite and rolls back atomically even after unmount", async () => {
    stubShellFetch({ localMode: true });
    const ed1 = makeArticle({
      id: "ed_1",
      annotation_count: 3,
      annotations: [
        {
          id: "ann_stat",
          article_id: "ed_1",
          paragraph_index: 1,
          start_offset: 18,
          end_offset: 29,
          quote_text: "9.8 percent",
          note_type: "data_stat",
          theme_id: "economy_development",
          note_body: "Urban inflation rate.",
          created_at: "2026-12-04T08:10:00Z",
          updated_at: "2026-12-04T08:10:00Z",
        },
        {
          id: "ann_vocab_1",
          article_id: "ed_1",
          paragraph_index: 0,
          start_offset: 0,
          end_offset: 9,
          quote_text: "Resilient",
          note_type: "vocabulary",
          theme_id: "economy_development",
          note_body: "Essay vocabulary 1.",
          created_at: "2026-12-04T08:11:00Z",
          updated_at: "2026-12-04T08:11:00Z",
        },
        {
          id: "ann_vocab_2",
          article_id: "ed_1",
          paragraph_index: 0,
          start_offset: 10,
          end_offset: 17,
          quote_text: "banking",
          note_type: "vocabulary",
          theme_id: "governance_institutions",
          note_body: "Essay vocabulary 2.",
          created_at: "2026-12-04T08:12:00Z",
          updated_at: "2026-12-04T08:12:00Z",
        },
      ],
    });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = setEditorialTransport(transport);

    const view = render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    // Populate feedCache and articleCache first
    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("3 notes")).toBeTruthy();
    });
    await session.getArticle("ed_1");

    // Switch to Essay Notebook and filter by data_stat (only 1 of 3 notes visible)
    await fireEvent.click(screen.getByRole("tab", { name: "Essay Notebook" }));
    await waitFor(() => {
      expect(screen.getByText("Urban inflation rate.")).toBeTruthy();
    });

    await fireEvent.change(screen.getByLabelText("Filter by Note Type"), {
      target: { value: "data_stat" },
    });
    await waitFor(() => {
      expect(screen.getByText("1 note")).toBeTruthy();
    });

    // Hold deleteAnnotation in-flight so we can check 0ms optimistic count AND unmount rollback
    const deferredDelete = transport.deferNext("deleteAnnotation");
    await fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    // Filtered notebook shows 0 notes, but cached summary & detail MUST be 2 (3 - 1), NOT 0!
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(2);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(2);

    // Unmount EssayNotebook while delete is still in-flight, then reject
    view.unmount();
    await deferredDelete.waitUntilCalled();
    deferredDelete.reject(new Error("Delete failed"));

    await waitFor(() => {
      expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(3);
      expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(3);
      const cachedNb = session.getCachedNotebook(
        session.buildNotebookCacheKey({ theme: "all", noteType: "data_stat", q: "" })
      );
      expect(cachedNb).toHaveLength(1);
      expect(cachedNb?.[0].id).toBe("ann_stat");
    });

    // Remount App -> Feed must show "3 notes" cleanly
    render(App);
    await waitFor(() => {
      expect(screen.getByRole("tab", { name: "Editorials" })).toBeTruthy();
    });
    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("3 notes")).toBeTruthy();
    });
  });

  it("reconciles and rolls back EditorialReader mutations across article navigation and unmount", async () => {
    stubShellFetch({ localMode: true });
    const ed1 = makeArticle({ id: "ed_1", title: "First Banking Essay" });
    const ed2 = makeArticle({
      id: "ed_2",
      title: "Second Trade Policy Essay",
      annotations: [],
      annotation_count: 0,
    });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1, ed2],
    });
    const session = setEditorialTransport(transport);

    render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("First Banking Essay")).toBeTruthy();
    });

    // Open First Banking Essay
    await fireEvent.click(screen.getByText("First Banking Essay"));
    await waitFor(() => {
      expect(screen.getByText(/Resilient banking oversight/i)).toBeTruthy();
    });

    // Start creating an annotation on ed_1 and navigate Back to Feed BEFORE it resolves
    const deferredCreate = transport.deferNext<EditorialAnnotation>("createAnnotation");
    const para0 = document.querySelector('p[data-paragraph-index="0"]') as HTMLElement;
    await fireEvent.click(para0);
    const popover = await screen.findByLabelText("Create editorial annotation");
    await fireEvent.input(within(popover).getByPlaceholderText(/Meaning, context/i), {
      target: { value: "Pending across navigation" },
    });
    await fireEvent.click(within(popover).getByRole("button", { name: "Save Note" }));

    // Immediately navigate back (unmounts EditorialReader) while create is pending
    await fireEvent.click(screen.getByRole("button", { name: /Back to Editorials/i }));
    await waitFor(() => {
      expect(screen.getByText("Second Trade Policy Essay")).toBeTruthy();
    });

    // Re-open ed_1 while create is STILL pending -> temp annotation must render with zero 404s
    await fireEvent.click(screen.getByText("First Banking Essay"));
    await waitFor(() => {
      expect(screen.getByText("Pending across navigation")).toBeTruthy();
    });

    // Edit that temp annotation before create settles -> queues in pendingTempEdits
    const deferredReplayUpdate = transport.deferNext<EditorialAnnotation>("updateAnnotation");
    const sidebar = screen.getByLabelText("Editorial notes and highlights");
    const editBtns = within(sidebar).getAllByRole("button", { name: "Edit" });
    await fireEvent.click(editBtns[0]);
    const editBox = sidebar.querySelector("textarea") as HTMLTextAreaElement;
    await fireEvent.input(editBox, { target: { value: "Queued edit while temp" } });
    await fireEvent.click(within(sidebar).getByRole("button", { name: "Save" }));
    expect(within(sidebar).getByText("Queued edit while temp")).toBeTruthy();

    // Navigate back to Feed & open ed_2 BEFORE create or replay resolves
    await fireEvent.click(screen.getByRole("button", { name: /Back to Editorials/i }));
    await fireEvent.click(screen.getByText("Second Trade Policy Essay"));
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Second Trade Policy Essay" })).toBeTruthy();
    });

    // Resolve createAnnotation -> promotes temp ID and dispatches queued updateAnnotation
    await deferredCreate.waitUntilCalled();
    deferredCreate.resolveDefault();

    // Now REJECT the replayed updateAnnotation -> ed_1 cache must roll back to created ("Pending across navigation")!
    await deferredReplayUpdate.waitUntilCalled();
    deferredReplayUpdate.reject(new Error("Replay edit rejected"));

    await waitFor(() => {
      const cachedEd1 = session.getCachedArticle("ed_1");
      expect(cachedEd1?.annotations.some((a) => a.note_body === "Pending across navigation")).toBe(
        true
      );
      expect(cachedEd1?.annotations.some((a) => a.id.startsWith("temp_"))).toBe(false);
    });
  });

  it("does not leak actionError across EditorialReader articleId switches to an uncached editorial", async () => {
    const ed1 = makeArticle({ id: "ed_1", title: "First Banking Essay", is_bookmarked: false });
    const ed2 = makeArticle({
      id: "ed_2",
      title: "Second Trade Policy Essay",
      annotations: [],
      annotation_count: 0,
    });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1, ed2],
    });
    setEditorialTransport(transport);

    const view = render(EditorialReader, {
      articleId: "ed_1",
      onBack: () => {},
    });

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "First Banking Essay" })).toBeTruthy();
    });

    const deferredBookmark = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    await fireEvent.click(screen.getByRole("button", { name: /Read Later/i }));
    await deferredBookmark.waitUntilCalled();

    // Switch articleId prop to uncached ed_2 while ed_1's bookmark mutation is still pending
    const deferredGetEd2 = transport.deferNext<EditorialArticleDetail>("getEditorial");
    await view.rerender({ articleId: "ed_2", onBack: () => {} });
    await deferredGetEd2.waitUntilCalled();

    // Reject ed_1's mutation while ed_2 is still loading
    deferredBookmark.reject(new Error("ed_1 bookmark error"));
    await Promise.resolve();

    // Now resolve ed_2 -> ed_2 must NOT render ed_1's stale actionError
    deferredGetEd2.resolveDefault();
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Second Trade Policy Essay" })).toBeTruthy();
    });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(/ed_1 bookmark error/i)).toBeNull();
  });

  it("ignores stale ImportEditorialModal URL preview response after close and reopen", async () => {
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [],
      previews: {
        "https://example.com/stale": {
          title: "Stale Preview Title",
          source_name: "Old Source",
          scope: "bangladesh",
          language: "en",
          url: "https://example.com/stale",
          author: "Old Author",
          published_at: "2026-12-04T07:00:00Z",
          word_count: 10,
          reading_time_min: 1,
          summary: "Stale summary.",
          paragraphs: ["Stale paragraph body."],
          themes: ["economy_development"],
        },
        "https://example.com/fresh": {
          title: "Fresh Preview Title",
          source_name: "New Source",
          scope: "international",
          language: "en",
          url: "https://example.com/fresh",
          author: "New Author",
          published_at: "2026-12-04T08:00:00Z",
          word_count: 10,
          reading_time_min: 1,
          summary: "Fresh summary.",
          paragraphs: ["Fresh paragraph body."],
          themes: [],
        },
      },
    });
    setEditorialTransport(transport);

    const deferredStalePreview = transport.deferNext<ImportUrlPreview>("importEditorialUrl");
    const view = render(ImportEditorialModal, {
      open: true,
      themes: makeMeta().themes,
      onClose: () => {},
      onSaved: () => {},
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Import URL" }));
    const urlInput = screen.getByPlaceholderText(/thedailystar\.net/i) as HTMLInputElement;
    await fireEvent.input(urlInput, { target: { value: "https://example.com/stale" } });
    await fireEvent.click(screen.getByRole("button", { name: "Fetch & Preview" }));
    await deferredStalePreview.waitUntilCalled();

    // Close and reopen modal before stale preview resolves
    await view.rerender({
      open: false,
      themes: makeMeta().themes,
      onClose: () => {},
      onSaved: () => {},
    });
    await view.rerender({
      open: true,
      themes: makeMeta().themes,
      onClose: () => {},
      onSaved: () => {},
    });

    // Stale preview resolves -> must NOT leak into reopened modal
    deferredStalePreview.resolveDefault();
    await Promise.resolve();
    await Promise.resolve();

    expect(screen.queryByDisplayValue("Stale Preview Title")).toBeNull();
    expect(screen.queryByText(/Extracted:/i)).toBeNull();

    // New modal session can switch to Import URL and fetch a fresh preview cleanly
    await fireEvent.click(screen.getByRole("tab", { name: "Import URL" }));
    const reopenedUrlInput = screen.getByPlaceholderText(/thedailystar\.net/i) as HTMLInputElement;
    await fireEvent.input(reopenedUrlInput, { target: { value: "https://example.com/fresh" } });
    await fireEvent.click(screen.getByRole("button", { name: "Fetch & Preview" }));

    await waitFor(() => {
      expect(screen.getByDisplayValue("Fresh Preview Title")).toBeTruthy();
    });
    expect(screen.queryByDisplayValue("Stale Preview Title")).toBeNull();
  });

  it("keeps sibling notes visible in EssayNotebook UI when delete fails after notebookCache clear", async () => {
    const a1: EditorialAnnotation = {
      id: "a1",
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      theme_id: "economy_development",
      note_body: "First note to delete",
      created_at: "2026-12-04T08:10:00Z",
      updated_at: "2026-12-04T08:10:00Z",
    };
    const a2: EditorialAnnotation = {
      id: "a2",
      article_id: "ed_1",
      paragraph_index: 1,
      start_offset: 18,
      end_offset: 29,
      quote_text: "9.8 percent",
      note_type: "data_stat",
      theme_id: "economy_development",
      note_body: "Sibling note must stay",
      created_at: "2026-12-04T08:11:00Z",
      updated_at: "2026-12-04T08:11:00Z",
    };
    const ed1 = makeArticle({ id: "ed_1", annotations: [a1, a2], annotation_count: 2 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = setEditorialTransport(transport);

    render(EssayNotebook, { onOpenArticle: () => {} });
    await waitFor(() => {
      expect(screen.getByText("First note to delete")).toBeTruthy();
      expect(screen.getByText("Sibling note must stay")).toBeTruthy();
    });

    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    const deferredDelete = transport.deferNext<void>("deleteAnnotation");
    const deleteButtons = screen.getAllByRole("button", { name: "Delete" });
    await fireEvent.click(deleteButtons[0]);
    await fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await deferredDelete.waitUntilCalled();

    // Another operation clears notebookCache while DELETE is in-flight
    session.invalidateNotebookCaches();
    expect(session.getCachedNotebook(nbKey)).toBeNull();

    deferredDelete.reject(new Error("Delete failed"));

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain("Delete failed");
      expect(screen.getByText("First note to delete")).toBeTruthy();
      expect(screen.getByText("Sibling note must stay")).toBeTruthy();
    });
    expect(session.getCachedNotebook(nbKey)?.map((n) => n.id)).toEqual(["a1", "a2"]);
  });

  it("filters Read articles, persists Read status filter across remount, and resets filters back to All", async () => {
    stubShellFetch({ localMode: true });
    const unreadArt = makeArticle({
      id: "ed_unread",
      title: "Unread Monetary Policy Essay",
      is_read: false,
    });
    const readArt = makeArticle({
      id: "ed_read",
      title: "Already Read Fiscal Policy Essay",
      is_read: true,
    });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [unreadArt, readArt],
    });
    setEditorialTransport(transport);

    const firstView = render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("Unread Monetary Policy Essay")).toBeTruthy();
      expect(screen.getByText("Already Read Fiscal Policy Essay")).toBeTruthy();
    });

    const statusGroup = screen.getByRole("group", { name: "Reading status" });
    const readTab = within(statusGroup).getByRole("button", { name: "Read" });
    await fireEvent.click(readTab);

    await waitFor(() => {
      expect(screen.getByText("Already Read Fiscal Policy Essay")).toBeTruthy();
      expect(screen.queryByText("Unread Monetary Policy Essay")).toBeNull();
    });
    expect(readTab.getAttribute("aria-pressed")).toBe("true");
    expect(
      transport
        .getCalls("listEditorials")
        .some((c) => (c.args[0] as { unread?: boolean } | undefined)?.unread === false)
    ).toBe(true);

    // Persists "read" across remount
    firstView.unmount();
    render(App);

    await waitFor(() => {
      const remountStatusGroup = screen.getByRole("group", { name: "Reading status" });
      expect(
        within(remountStatusGroup).getByRole("button", { name: "Read" }).getAttribute("aria-pressed")
      ).toBe("true");
      expect(screen.getByText("Already Read Fiscal Policy Essay")).toBeTruthy();
      expect(screen.queryByText("Unread Monetary Policy Essay")).toBeNull();
    });

    // Combine with non-matching search so Reset Filters button appears, then reset
    await fireEvent.input(screen.getByLabelText("Search editorials"), {
      target: { value: "nonexistent-query-xyz" },
    });
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Reset Filters" })).toBeTruthy();
    });
    await fireEvent.click(screen.getByRole("button", { name: "Reset Filters" }));

    await waitFor(() => {
      const resetStatusGroup = screen.getByRole("group", { name: "Reading status" });
      expect(
        within(resetStatusGroup).getByRole("button", { name: "All" }).getAttribute("aria-pressed")
      ).toBe("true");
      expect(screen.getByText("Unread Monetary Policy Essay")).toBeTruthy();
      expect(screen.getByText("Already Read Fiscal Policy Essay")).toBeTruthy();
    });
  });

  it("marks unread article read from bottom bar, returns immediately with coherent Unread/Read caches, and rolls back on failure", async () => {
    stubShellFetch({ localMode: true });
    const ed1 = makeArticle({
      id: "ed_1",
      title: "Unread Banking Reform Essay",
      is_read: false,
    });
    const ed2 = makeArticle({
      id: "ed_2",
      title: "Second Unread Essay",
      is_read: false,
    });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1, ed2],
    });
    setEditorialTransport(transport);

    render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("Unread Banking Reform Essay")).toBeTruthy();
    });

    const statusGroup = screen.getByRole("group", { name: "Reading status" });
    await fireEvent.click(within(statusGroup).getByRole("button", { name: "Unread" }));
    await waitFor(() => {
      expect(
        within(statusGroup).getByRole("button", { name: "Unread" }).getAttribute("aria-pressed")
      ).toBe("true");
    });

    // Defer updateEditorial so we can observe 0ms return + cache coherence while PATCH is in flight
    const deferredPatch = transport.deferNext<EditorialArticleDetail>("updateEditorial");

    await fireEvent.click(screen.getByText("Unread Banking Reform Essay"));
    const footer = await screen.findByLabelText("Article reading actions");
    await fireEvent.click(within(footer).getByRole("button", { name: "Mark as Read" }));

    // Immediately returned to Unread feed and ed_1 is already absent even before PATCH resolves
    await waitFor(() => {
      expect(screen.getByText("Second Unread Essay")).toBeTruthy();
      expect(screen.queryByText("Unread Banking Reform Essay")).toBeNull();
    });

    await deferredPatch.waitUntilCalled();
    deferredPatch.resolveDefault();

    // Switch to Read tab -> ed_1 now appears
    const feedStatusGroup = screen.getByRole("group", { name: "Reading status" });
    await fireEvent.click(within(feedStatusGroup).getByRole("button", { name: "Read" }));
    await waitFor(() => {
      expect(screen.getByText("Unread Banking Reform Essay")).toBeTruthy();
    });

    // Now test rollback when PATCH fails for ed_2 from Unread feed
    await fireEvent.click(within(feedStatusGroup).getByRole("button", { name: "Unread" }));
    await waitFor(() => {
      expect(screen.getByText("Second Unread Essay")).toBeTruthy();
    });

    const deferredFailPatch = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    await fireEvent.click(screen.getByText("Second Unread Essay"));
    const footer2 = await screen.findByLabelText("Article reading actions");
    await fireEvent.click(within(footer2).getByRole("button", { name: "Mark as Read" }));

    // Optimistically gone from Unread feed
    await waitFor(() => {
      expect(screen.queryByText("Second Unread Essay")).toBeNull();
    });

    // Reject PATCH -> rolls back Unread cache so ed_2 reappears
    await deferredFailPatch.waitUntilCalled();
    deferredFailPatch.reject(new Error("Server unavailable"));

    await waitFor(() => {
      expect(screen.getByText("Second Unread Essay")).toBeTruthy();
    });
  });

  it("toggles an already-read article back to unread in place from the bottom bar", async () => {
    stubShellFetch({ localMode: true });
    const readArt = makeArticle({
      id: "ed_read_1",
      title: "Completed Trade Policy Essay",
      is_read: true,
    });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [readArt],
    });
    setEditorialTransport(transport);

    render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("Completed Trade Policy Essay")).toBeTruthy();
    });

    await fireEvent.click(screen.getByText("Completed Trade Policy Essay"));
    const footer = await screen.findByLabelText("Article reading actions");
    const bottomBtn = within(footer).getByRole("button", { name: "✓ Read (Mark Unread)" });
    await fireEvent.click(bottomBtn);

    // Stays in EditorialReader and updates button text to Mark as Read
    await waitFor(() => {
      expect(screen.getByLabelText("Article reading actions")).toBeTruthy();
      expect(within(footer).getByRole("button", { name: "Mark as Read" })).toBeTruthy();
    });
  });

  it("navigates via Explore Other Articles and BCS Editorials header tab, hides footer in Markdown edit mode, and restores feed scroll", async () => {
    stubShellFetch({ localMode: true });
    const ed1 = makeArticle({
      id: "ed_1",
      title: "Scroll & Navigation Test Essay",
      is_read: false,
      scope: "bangladesh",
    });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    setEditorialTransport(transport);

    const prevScrollYDescriptor = Object.getOwnPropertyDescriptor(window, "scrollY");
    const prevScrollTo = window.scrollTo;
    let currentScrollY = 0;
    Object.defineProperty(window, "scrollY", {
      configurable: true,
      get: () => currentScrollY,
    });
    const scrollToSpy = vi.fn((options?: ScrollToOptions | number, yArg?: number) => {
      if (typeof options === "number") {
        currentScrollY = typeof yArg === "number" ? yArg : 0;
      } else if (options && typeof options.top === "number") {
        currentScrollY = options.top;
      }
    });
    window.scrollTo = scrollToSpy as unknown as typeof window.scrollTo;

    try {
      render(App);
      await waitFor(() => {
        expect(screen.getByText("News Headline Sample")).toBeTruthy();
      });

      await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
      await waitFor(() => {
        expect(screen.getByText("Scroll & Navigation Test Essay")).toBeTruthy();
      });

      // Activate Bangladesh filter and simulate scrolling down the feed
      const bdBtn = screen.getByRole("button", { name: "Bangladesh" });
      await fireEvent.click(bdBtn);
      currentScrollY = 480;

      // Open article -> saves feed scroll (480) and resets reader scroll to 0
      await fireEvent.click(screen.getByText("Scroll & Navigation Test Essay"));
      const footer = await screen.findByLabelText("Article reading actions");
      await waitFor(() => {
        expect(scrollToSpy).toHaveBeenCalledWith({ top: 0 });
      });

      // Footer is hidden while editing Markdown
      await fireEvent.click(screen.getByRole("button", { name: "Edit Markdown" }));
      expect(screen.queryByLabelText("Article reading actions")).toBeNull();
      await fireEvent.click(screen.getByRole("button", { name: "Close Editor" }));
      const reopenedFooter = screen.getByLabelText("Article reading actions");

      // Click Explore Other Articles -> returns to feed, preserves filter, keeps unread, restores scroll 480
      scrollToSpy.mockClear();
      await fireEvent.click(
        within(reopenedFooter).getByRole("button", { name: "Explore Other Articles" })
      );

      await waitFor(() => {
        expect(screen.getByText("Scroll & Navigation Test Essay")).toBeTruthy();
        expect(screen.getByRole("button", { name: "Bangladesh" }).getAttribute("aria-pressed")).toBe(
          "true"
        );
        expect(scrollToSpy).toHaveBeenCalledWith({ top: 480 });
      });
      expect(transport.getCalls("updateEditorial")).toHaveLength(0);

      // Re-open article, then click BCS Editorials header tab -> returns to feed
      await fireEvent.click(screen.getByText("Scroll & Navigation Test Essay"));
      await screen.findByLabelText("Article reading actions");

      await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
      await waitFor(() => {
        expect(screen.getByText("Scroll & Navigation Test Essay")).toBeTruthy();
        expect(screen.queryByLabelText("Article reading actions")).toBeNull();
      });
    } finally {
      window.scrollTo = prevScrollTo;
      if (prevScrollYDescriptor) {
        Object.defineProperty(window, "scrollY", prevScrollYDescriptor);
      }
    }
  });

  it("supports Ctrl/Meta/Shift+click sentence mode, keeps double-click free for dictionary extensions, and toggles Paragraph scope", async () => {
    stubShellFetch({ localMode: true });
    const ed = makeArticle({
      id: "ed_shortcuts",
      title: "Shortcut Behavior Essay",
      paragraphs: [
        "First analytical sentence here. Second analytical sentence follows.",
        "Closing paragraph examining fiscal policy space.",
      ],
      annotations: [],
      annotation_count: 0,
    });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed],
    });
    setEditorialTransport(transport);

    render(EditorialReader, {
      props: {
        articleId: "ed_shortcuts",
        onBack: () => {},
      },
    });

    await waitFor(() => {
      expect(screen.getByText("Shortcut Behavior Essay")).toBeTruthy();
    });

    const para0 = document.querySelector('p[data-paragraph-index="0"]') as HTMLElement;

    // 1. Ctrl+click opens Sentence mode immediately
    await fireEvent.click(para0, { ctrlKey: true });
    const ctrlPopover = await screen.findByLabelText("Create editorial annotation");
    expect(within(ctrlPopover).getByRole("button", { name: "Sentence" }).getAttribute("aria-pressed")).toBe("true");
    expect(within(ctrlPopover).getByText("First analytical sentence here.")).toBeTruthy();

    // Switch to Paragraph scope and save full paragraph
    await fireEvent.click(within(ctrlPopover).getByRole("button", { name: "Paragraph" }));
    expect(
      within(ctrlPopover).getByText(
        "First analytical sentence here. Second analytical sentence follows."
      )
    ).toBeTruthy();
    await fireEvent.click(within(ctrlPopover).getByRole("button", { name: "Save Highlight" }));
    await waitFor(() => {
      expect(transport.getCalls("createAnnotation")).toHaveLength(1);
    });

    // 2. Meta+click and Shift+click also open Sentence mode
    await fireEvent.click(para0, { metaKey: true });
    let sentencePopover = await screen.findByLabelText("Create editorial annotation");
    expect(
      within(sentencePopover).getByRole("button", { name: "Sentence" }).getAttribute("aria-pressed")
    ).toBe("true");
    await fireEvent.click(within(sentencePopover).getByRole("button", { name: "Cancel" }));

    await fireEvent.click(para0, { shiftKey: true });
    sentencePopover = await screen.findByLabelText("Create editorial annotation");
    expect(
      within(sentencePopover).getByRole("button", { name: "Sentence" }).getAttribute("aria-pressed")
    ).toBe("true");
    await fireEvent.click(within(sentencePopover).getByRole("button", { name: "Cancel" }));

    // 3. Double-click leaves popover closed even after single-click disambiguation window
    await fireEvent.mouseDown(para0, { detail: 2 });
    await fireEvent.click(para0, { detail: 2 });
    await fireEvent.dblClick(para0);
    await new Promise((resolve) => setTimeout(resolve, 320));
    expect(screen.queryByLabelText("Create editorial annotation")).toBeNull();

    // 4. Desktop full-paragraph drag selection where endContainer lands on next <p> offset 0
    const para1 = document.querySelector('p[data-paragraph-index="1"]') as HTMLElement;
    const range = document.createRange();
    range.setStart(para0.firstChild!, 0);
    range.setEnd(para1.firstChild!, 0);
    const sel = window.getSelection();
    sel?.removeAllRanges();
    sel?.addRange(range);

    await fireEvent.mouseUp(para0);
    const rangePopover = await screen.findByLabelText("Create editorial annotation");
    expect(within(rangePopover).getByText("Selection")).toBeTruthy();
    expect(
      within(rangePopover).getByText(
        "First analytical sentence here. Second analytical sentence follows."
      )
    ).toBeTruthy();
  });

  it("shows mobile selection action bar on touch selectionchange and opens mobile notes drawer from FAB and mark tap", async () => {
    const prevInnerWidth = window.innerWidth;
    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      writable: true,
      value: 390,
    });

    try {
      stubShellFetch({ localMode: true });
      const ed = makeArticle({
        id: "ed_mobile",
        title: "Mobile Reader Essay",
        paragraphs: [
          "Sustained export diversification requires logistics reform and tariff rationalization.",
          "Domestic revenue mobilization remains essential for climate resilience.",
        ],
        annotation_count: 1,
        annotations: [
          {
            id: "ann_mob_1",
            article_id: "ed_mobile",
            paragraph_index: 1,
            start_offset: 0,
            end_offset: 29,
            quote_text: "Domestic revenue mobilization",
            note_type: "policy_concept",
            theme_id: null,
            note_body: "Tax-to-GDP bottleneck.",
            created_at: "2026-12-01T00:00:00Z",
            updated_at: "2026-12-01T00:00:00Z",
          },
        ],
      });
      const transport = createInMemoryEditorialTransport({
        meta: makeMeta(),
        articles: [ed],
      });
      setEditorialTransport(transport);

      render(EditorialReader, {
        props: {
          articleId: "ed_mobile",
          onBack: () => {},
        },
      });

      await waitFor(() => {
        expect(screen.getByText("Mobile Reader Essay")).toBeTruthy();
      });

      const para0 = document.querySelector('p[data-paragraph-index="0"]') as HTMLElement;
      const para1 = document.querySelector('p[data-paragraph-index="1"]') as HTMLElement;
      const articleBody = document.querySelector(".article-body") as HTMLElement;

      // Simulate touch interaction + full-paragraph selectionchange
      const pointerDownEvt = new Event("pointerdown", { bubbles: true });
      Object.defineProperty(pointerDownEvt, "pointerType", { value: "touch" });
      articleBody.dispatchEvent(pointerDownEvt);

      const range1 = document.createRange();
      range1.setStart(para0.firstChild!, 0);
      range1.setEnd(para1.firstChild!, 0);
      const sel = window.getSelection();
      sel?.removeAllRanges();
      sel?.addRange(range1);
      document.dispatchEvent(new Event("selectionchange"));

      // Selection Action Bar appears -> Add Note opens composer with full paragraph
      const actionBar = await screen.findByRole("region", { name: "Selection actions" });
      expect(within(actionBar).getByText(/Sustained export diversification/i)).toBeTruthy();
      await fireEvent.click(within(actionBar).getByRole("button", { name: "Add Note" }));

      const popover = await screen.findByLabelText("Create editorial annotation");
      expect(
        within(popover).getByText(
          "Sustained export diversification requires logistics reform and tariff rationalization."
        )
      ).toBeTruthy();
      await fireEvent.click(within(popover).getByRole("button", { name: "Cancel" }));

      // Second touch selection -> 1-tap Highlight saves immediately without opening composer
      const p0TextNode = document.createTreeWalker(para0, NodeFilter.SHOW_TEXT).nextNode() as Text;
      const range2 = document.createRange();
      range2.setStart(p0TextNode, 0);
      range2.setEnd(p0TextNode, 29);
      sel?.removeAllRanges();
      sel?.addRange(range2);
      document.dispatchEvent(new Event("selectionchange"));

      const actionBar2 = await screen.findByRole("region", { name: "Selection actions" });
      await fireEvent.click(within(actionBar2).getByRole("button", { name: "Highlight" }));
      expect(screen.queryByLabelText("Create editorial annotation")).toBeNull();
      await waitFor(() => {
        expect(transport.getCalls("createAnnotation")).toHaveLength(1);
      });

      // Mobile Notes FAB opens and closes the drawer
      const sidebarColumn = document.querySelector(".sidebar-column") as HTMLElement;
      expect(sidebarColumn.classList.contains("mobile-sheet-open")).toBe(false);
      await fireEvent.click(screen.getByRole("button", { name: "Open notes and highlights" }));
      expect(sidebarColumn.classList.contains("mobile-sheet-open")).toBe(true);
      await fireEvent.click(screen.getByRole("button", { name: "Close notes drawer" }));
      expect(sidebarColumn.classList.contains("mobile-sheet-open")).toBe(false);

      // Tapping an existing <mark> at narrow viewport opens Notes drawer with active annotation
      const mark = document.querySelector('mark[data-annotation-id="ann_mob_1"]') as HTMLElement;
      await fireEvent.click(mark);
      expect(sidebarColumn.classList.contains("mobile-sheet-open")).toBe(true);
      await waitFor(() => {
        const activeCard = sidebarColumn.querySelector(".note-card.active");
        expect(activeCard?.textContent).toContain("Tax-to-GDP bottleneck.");
      });
    } finally {
      Object.defineProperty(window, "innerWidth", {
        configurable: true,
        writable: true,
        value: prevInnerWidth,
      });
    }
  });
});
