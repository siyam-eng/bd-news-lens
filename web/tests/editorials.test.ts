import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../src/App.svelte";
import EditorialReader from "../src/components/editorials/EditorialReader.svelte";
import EssayNotebook from "../src/components/editorials/EssayNotebook.svelte";
import ImportEditorialModal from "../src/components/editorials/ImportEditorialModal.svelte";
import { resetAuthState } from "../src/lib/auth";
import {
  clearEditorialCaches,
  createEditorialSession,
  createHttpEditorialTransport,
  createInMemoryEditorialTransport,
  resetEditorialSession,
  setEditorialTransport,
} from "../src/lib/editorialSession";
import type {
  EditorialAnnotation,
  EditorialArticleDetail,
  EditorialsMeta,
  ImportUrlPreview,
} from "../src/lib/editorialTypes";
import type { DigestV1 } from "../src/lib/types";

function makeDigest(): DigestV1 {
  return {
    schema_version: 1,
    generated_at: "2026-12-04T08:00:00Z",
    generated_at_bst: "2026-12-04 14:00 BDT",
    llm_mode: "full",
    models_used: {
      embedding: "gemini-embedding-2",
      analysis: "gemini-4-neon",
    },
    stats: {
      sources_total: 1,
      sources_synced: 1,
      articles_in_window: 4,
      stories_total: 1,
      stories_analyzed: 1,
      blindspots_count: 0,
      api_calls_made: 1,
      cache_hits: 0,
    },
    perspectives_meta: {
      mainstream_liberal: {
        label_en: "Mainstream Civic",
        label_bn: "মূলধারা",
        color: "#2563eb",
      },
    },
    source_health: [
      {
        source_id: "prothom_alo",
        name: "Prothom Alo",
        name_bn: "প্রথম আলো",
        language: "bn",
        perspective: "mainstream_liberal",
        status: "ok",
        articles_found: 4,
        new_articles: 2,
        latency_ms: 150,
        error_message: null,
      },
    ],
    stories: [
      {
        cluster_id: "c_1",
        rank: 1,
        importance_score: 90,
        score_breakdown: {
          breadth: 30,
          diversity: 20,
          prominence: 18,
          recency: 12,
          impact: 10,
        },
        topic: "Economy",
        is_blindspot: false,
        blindspot_type: null,
        blindspot_label_en: null,
        blindspot_label_bn: null,
        headline_en: "News Headline Sample",
        headline_bn: "সংবাদ শিরোনাম",
        summary_en: "Sample news summary.",
        summary_bn: "নমুনা সারসংক্ষেপ।",
        framing_en: [],
        framing_bn: [],
        latest_published_at: "2026-12-04T07:30:00Z",
        coverage: {
          article_count: 1,
          unique_orgs: 1,
          bangla_count: 0,
          english_count: 1,
          by_perspective: { mainstream_liberal: 1 },
        },
        articles: [],
      },
    ],
  };
}

function makeMeta(): EditorialsMeta {
  return {
    refreshing: false,
    last_run_at: "2026-12-04T14:00:00+06:00",
    last_error: null,
    grading: false,
    llm_grading_available: true,
    llm_graded_count: 0,
    total_articles_count: 1,
    last_grade_error: null,
    themes: [
      {
        id: "economy_development",
        label: "Economy & Development",
        description: "Macroeconomics, inflation, banking, LDC graduation",
        color: "#0b6b4f",
      },
      {
        id: "governance_institutions",
        label: "Governance & Institutions",
        description: "Public administration, rule of law, accountability",
        color: "#1d4ed8",
      },
    ],
    sources: [
      {
        id: "daily_star_opinion",
        name: "The Daily Star Opinion",
        scope: "bangladesh",
        language: "en",
        enabled: true,
        last_status: "ok",
        last_articles_found: 6,
        last_new_articles: 2,
        last_latency_ms: 320,
        last_error: null,
      },
      {
        id: "project_syndicate",
        name: "Project Syndicate",
        scope: "international",
        language: "en",
        enabled: true,
        last_status: "ok",
        last_articles_found: 4,
        last_new_articles: 1,
        last_latency_ms: 410,
        last_error: null,
      },
    ],
  };
}

function makeArticle(overrides: Partial<EditorialArticleDetail> = {}): EditorialArticleDetail {
  return {
    id: "ed_1",
    source_id: "daily_star_opinion",
    source_name: "The Daily Star Opinion",
    scope: "bangladesh",
    language: "en",
    url: "https://www.thedailystar.net/opinion/editorial/banking-reform",
    title: "Restoring Credibility in Banking Governance",
    author: "Editorial Board",
    published_at: "2026-12-04T06:00:00Z",
    fetched_at: "2026-12-04T08:00:00Z",
    word_count: 420,
    reading_time_min: 2,
    summary: "Non-performing loans have constrained capital allocation and weakened monetary transmission.",
    themes: ["economy_development", "governance_institutions"],
    is_manual: false,
    is_read: false,
    is_bookmarked: false,
    annotation_count: 1,
    grade: {
      total_score: 86,
      priority_tier: "must_read",
      relevance_score: 30,
      bd_relevance: 92,
      global_influence: 54,
      analytical_depth_score: 25,
      author_authority_score: 14,
      essay_craft_score: 17,
      author_type: "editorial_board",
      author_bio: "The Daily Star Editorial Board",
      analytical_mode: "data_policy",
      bcs_papers: ["essay", "bd_affairs"],
      verdict: "Strong empirical analysis of Bangladesh banking NPLs and monetary policy.",
      grading_source: "heuristic",
      grading_model: null,
      graded_at: "2026-12-04T08:00:00Z",
    },
    paragraphs: [
      "Resilient banking oversight requires independent supervision and transparent asset quality reviews.",
      "Inflation reached 9.8 percent in urban centers while private credit growth slowed sharply.",
    ],
    annotations: [
      {
        id: "ann_1",
        article_id: "ed_1",
        paragraph_index: 1,
        start_offset: 18,
        end_offset: 29,
        quote_text: "9.8 percent",
        note_type: "data_stat",
        theme_id: "economy_development",
        note_body: "Key urban inflation figure for BCS economics essay.",
        created_at: "2026-12-04T08:10:00Z",
        updated_at: "2026-12-04T08:10:00Z",
      },
    ],
    ...overrides,
  };
}

function makeArticles(): EditorialArticleDetail[] {
  return [makeArticle()];
}

function stubShellFetch(options: { localMode?: boolean } = {}) {
  const localMode = options.localMode ?? true;
  const digest = makeDigest();
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const pathname = new URL(String(input), "http://localhost").pathname;

    if (pathname.endsWith("/data/digest.json")) {
      return new Response(JSON.stringify(digest), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    if (pathname.endsWith("/api/status")) {
      if (!localMode) {
        return new Response("Not Found", { status: 404 });
      }
      return new Response(
        JSON.stringify({
          mode: "local",
          refreshing: false,
          stage: "idle",
          stage_detail: null,
          last_run_at: "2026-12-04T14:00:00+06:00",
          last_error: null,
          llm_enabled: false,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }

    return new Response("Not Found", { status: 404 });
  });

  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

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

    // Open EditorialReader and verify BCS Evaluation Summary card
    await fireEvent.click(screen.getByText("Restoring Credibility in Banking Governance"));
    const evalCard = await screen.findByLabelText("BCS Evaluation Summary");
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
      expect(screen.getByLabelText("BCS Evaluation Summary")).toBeTruthy();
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
});

describe("EditorialSession unit contracts", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    resetAuthState();
    clearEditorialCaches();
    resetEditorialSession();
  });

  it("caches metadata with 30s SWR, deduplicates concurrent fetches, and bypasses when refreshing/grading or forced", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-04T10:00:00Z"));

    const transport = createInMemoryEditorialTransport({ meta: makeMeta() });
    const session = createEditorialSession(transport);

    const deferredMeta = transport.deferNext<EditorialsMeta>("fetchMeta");
    const p1 = session.fetchMeta();
    const p2 = session.fetchMeta();
    expect(transport.getCalls("fetchMeta")).toHaveLength(1);
    await deferredMeta.waitUntilCalled();
    deferredMeta.resolveDefault();
    await Promise.all([p1, p2]);

    // Within 30s -> served from SWR cache
    vi.advanceTimersByTime(15_000);
    await session.fetchMeta();
    expect(transport.getCalls("fetchMeta")).toHaveLength(1);

    // Forced fetch bypasses TTL
    await session.fetchMeta(true);
    expect(transport.getCalls("fetchMeta")).toHaveLength(2);

    // Past 30s -> refetches
    vi.advanceTimersByTime(31_000);
    await session.fetchMeta();
    expect(transport.getCalls("fetchMeta")).toHaveLength(3);

    // Active refreshing/grading bypasses TTL even at t+1s
    transport.setMeta({ refreshing: true });
    await session.fetchMeta(true);
    vi.advanceTimersByTime(1_000);
    await session.fetchMeta();
    expect(transport.getCalls("fetchMeta")).toHaveLength(5);
  });

  it("enforces LRU limits (40 articles, 24 feeds, 16 notebooks) and guards prefetch against concurrent mutations", async () => {
    const articles = Array.from({ length: 42 }, (_, i) =>
      makeArticle({ id: `ed_${i + 1}`, title: `Editorial ${i + 1}`, annotations: [], annotation_count: 0 })
    );
    const transport = createInMemoryEditorialTransport({ meta: makeMeta(), articles });
    const session = createEditorialSession(transport);

    // Fill 40 articles, touch ed_1 to refresh recency, add ed_41 -> ed_2 evicted
    for (let i = 1; i <= 40; i++) {
      session.setCachedArticle(articles[i - 1]);
    }
    expect(session.getCachedArticle("ed_1")?.id).toBe("ed_1");
    session.setCachedArticle(articles[40]);
    expect(session.getCachedArticle("ed_2")).toBeNull();
    expect(session.getCachedArticle("ed_1")?.id).toBe("ed_1");

    // Feed LRU limit 24
    for (let i = 1; i <= 25; i++) {
      session.setCachedFeed(`feed_${i}`, { total: 0, articles: [] });
    }
    expect(session.getCachedFeed("feed_1")).toBeNull();
    expect(session.getCachedFeed("feed_25")).not.toBeNull();

    // Notebook LRU limit 16
    for (let i = 1; i <= 17; i++) {
      session.setCachedNotebook(`nb_${i}`, []);
    }
    expect(session.getCachedNotebook("nb_1")).toBeNull();
    expect(session.getCachedNotebook("nb_17")).not.toBeNull();

    // Epoch guard: hover prefetch started before toggleBookmark cannot overwrite newer optimistic state
    session.clearCaches();
    await session.loadFeed({}, "all");
    const deferredGet = transport.deferNext<EditorialArticleDetail>("getEditorial");
    const deferredPatch = transport.deferNext<EditorialArticleDetail>("updateEditorial");

    session.prefetchArticle("ed_1");
    session.prefetchArticle("ed_1"); // deduplicated!
    expect(transport.getCalls("getEditorial")).toHaveLength(1);

    const togglePromise = session.toggleBookmark("ed_1");
    await deferredGet.waitUntilCalled();
    deferredGet.resolve(makeArticle({ id: "ed_1", is_bookmarked: false }));

    await waitFor(() => {
      // Stale prefetch must NOT overwrite optimistic is_bookmarked: true in feedCache or articleCache
      expect(session.getCachedArticleSummary("ed_1")?.is_bookmarked).toBe(true);
    });

    await deferredPatch.waitUntilCalled();
    deferredPatch.resolveDefault();
    await togglePromise;
    expect(session.getCachedArticleSummary("ed_1")?.is_bookmarked).toBe(true);
  });

  it("handles out-of-order toggle revisions across Feed and Reader and rolls back Markdown + annotation edits on navigation", async () => {
    const ed1 = makeArticle({ id: "ed_1", is_bookmarked: false, is_read: false });
    const ed2 = makeArticle({ id: "ed_2", is_bookmarked: false, is_read: false });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1, ed2],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");
    await session.getArticle("ed_2");

    // Rapid bookmark toggles: rev 1 (true) then rev 2 (false); rev 2 settles first, rev 1 rejects/resolves later
    const d1 = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const d2 = transport.deferNext<EditorialArticleDetail>("updateEditorial");

    const p1 = session.toggleBookmark("ed_1");
    expect(session.getCachedArticle("ed_1")?.is_bookmarked).toBe(true);
    const p2 = session.toggleBookmark("ed_1");
    expect(session.getCachedArticle("ed_1")?.is_bookmarked).toBe(false);

    // Independent article ed_2 read toggle uses separate rev key
    await session.toggleRead("ed_2");
    expect(session.getCachedArticle("ed_2")?.is_read).toBe(true);

    await d2.waitUntilCalled();
    d2.resolveDefault();
    await p2;

    await d1.waitUntilCalled();
    d1.reject(new Error("Stale failure should be ignored"));
    const res1 = await p1;
    expect(res1.stale).toBe(true);
    expect(session.getCachedArticle("ed_1")?.is_bookmarked).toBe(false);
    expect(session.getCachedArticleSummary("ed_1")?.is_bookmarked).toBe(false);

    // Markdown save failure preserves in-flight created annotations while rolling back title/body
    const mdDefer = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const mdPromise = session.saveEditorialMarkdown("ed_1", {
      title: "Edited Title",
      body_markdown: "Changed paragraph one.\n\nInflation reached 9.8 percent in urban centers.",
    });
    expect(session.getCachedArticle("ed_1")?.title).toBe("Edited Title");

    // In-flight annotation created while Markdown save is pending
    const annHandle = session.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 7,
      quote_text: "Changed",
      note_type: "vocabulary",
      note_body: "In-flight note",
    });
    await annHandle.promise;

    await mdDefer.waitUntilCalled();
    mdDefer.reject(new Error("Save failed"));
    const mdRes = await mdPromise;
    expect(mdRes.ok).toBe(false);
    const afterRollback = session.getCachedArticle("ed_1")!;
    expect(afterRollback.title).toBe("Restoring Credibility in Banking Governance");
    expect(afterRollback.annotations.some((a) => a.note_body === "In-flight note")).toBe(true);
    expect(afterRollback.annotations.some((a) => a.id === "ann_1")).toBe(true);

    // Delete annotation failure restores at original index
    const delDefer = transport.deferNext<void>("deleteAnnotation");
    const delPromise = session.deleteAnnotation("ed_1", "ann_1");
    expect(session.getCachedArticle("ed_1")?.annotations.some((a) => a.id === "ann_1")).toBe(false);
    await delDefer.waitUntilCalled();
    delDefer.reject(new Error("Cannot delete"));
    await delPromise;
    expect(session.getCachedArticle("ed_1")?.annotations[0].id).toBe("ann_1");
  });

  it("rolls back annotation update, notebook edit, and failed createAnnotation, and caches saved importEditorialUrl", async () => {
    const ed1 = makeArticle({ id: "ed_1", annotation_count: 1 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
      previews: {
        "https://example.com/essay": {
          title: "Imported Fiscal Reform Essay",
          source_name: "Financial Express",
          scope: "bangladesh",
          language: "en",
          url: "https://example.com/essay",
          author: "Guest Economist",
          published_at: "2026-12-04T07:00:00Z",
          word_count: 12,
          reading_time_min: 1,
          summary: "Tax-to-GDP ratio remains structurally low.",
          paragraphs: ["Tax-to-GDP ratio remains structurally low."],
          themes: ["economy_development"],
        },
      },
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");
    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    await session.loadNotebook({}, nbKey);

    // Failed updateAnnotation rolls back articleCache
    const updDefer = transport.deferNext<EditorialAnnotation>("updateAnnotation");
    const updPromise = session.updateAnnotation("ed_1", "ann_1", { note_body: "Optimistic note" });
    expect(session.getCachedArticle("ed_1")?.annotations[0].note_body).toBe("Optimistic note");
    await updDefer.waitUntilCalled();
    updDefer.reject(new Error("Patch failed"));
    const updRes = await updPromise;
    expect(updRes.ok).toBe(false);
    expect(session.getCachedArticle("ed_1")?.annotations[0].note_body).toBe(
      "Key urban inflation figure for BCS economics essay."
    );

    // Reload notebook cache, then failed updateNotebookAnnotation rolls back notebookCache + articleCache
    await session.loadNotebook({}, nbKey);
    const nbUpdDefer = transport.deferNext<EditorialAnnotation>("updateAnnotation");
    const nbUpdPromise = session.updateNotebookAnnotation("ann_1", { note_body: "NB edit" }, nbKey);
    expect(session.getCachedNotebook(nbKey)?.[0].note_body).toBe("NB edit");
    expect(session.getCachedArticle("ed_1")?.annotations[0].note_body).toBe("NB edit");
    await nbUpdDefer.waitUntilCalled();
    nbUpdDefer.reject(new Error("NB update failed"));
    const nbUpdRes = await nbUpdPromise;
    expect(nbUpdRes.ok).toBe(false);
    expect(session.getCachedNotebook(nbKey)?.[0].note_body).toBe(
      "Key urban inflation figure for BCS economics essay."
    );
    expect(session.getCachedArticle("ed_1")?.annotations[0].note_body).toBe(
      "Key urban inflation figure for BCS economics essay."
    );

    // Failed createAnnotation removes tempId and restores annotation_count
    const createDefer = transport.deferNext<EditorialAnnotation>("createAnnotation");
    const handle = session.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      note_body: "Will fail",
    });
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(2);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(2);
    await createDefer.waitUntilCalled();
    createDefer.reject(new Error("Create failed"));
    const createRes = await handle.promise;
    expect(createRes.ok).toBe(false);
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(1);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(1);

    // importEditorialUrl preview does not cache, save: true caches article and invalidates feedCache
    const preview = await session.importEditorialUrl({
      url: "https://example.com/essay",
      save: false,
    });
    expect(preview.title).toBe("Imported Fiscal Reform Essay");
    expect(session.getCachedFeed("feed_all")).not.toBeNull();

    const saved = await session.importEditorialUrl({
      url: "https://example.com/essay",
      save: true,
    });
    expect(session.getCachedArticle(saved.id)?.title).toBe("Imported Fiscal Reform Essay");
    expect(session.getCachedFeed("feed_all")).toBeNull();
  });

  it("reconciles pre-existing temp createAnnotation promoted during failing saveEditorialMarkdown without zombie duplicates", async () => {
    const ed1 = makeArticle({ id: "ed_1", annotations: [], annotation_count: 0 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");

    // 1. createAnnotation starts BEFORE saveEditorialMarkdown
    const deferredCreate = transport.deferNext<EditorialAnnotation>("createAnnotation");
    const createHandle = session.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      note_body: "Pre-existing pending note",
    });

    // 2. saveEditorialMarkdown starts while createAnnotation is still pending (prevArticle has temp_*)
    const deferredMdSave = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const mdPromise = session.saveEditorialMarkdown("ed_1", {
      title: "Edited Banking Title",
      body_markdown:
        "Resilient banking oversight requires independent supervision.\n\nInflation reached 9.8 percent.",
    });

    // 3. createAnnotation resolves while saveEditorialMarkdown is still in-flight
    await deferredCreate.waitUntilCalled();
    deferredCreate.resolveDefault();
    const createRes = await createHandle.promise;
    expect(createRes.ok).toBe(true);
    const realId = createRes.data!.id;

    // 4. saveEditorialMarkdown rejects -> must NOT duplicate realId alongside zombie temp_*
    await deferredMdSave.waitUntilCalled();
    deferredMdSave.reject(new Error("Markdown save failed"));
    const mdRes = await mdPromise;
    expect(mdRes.ok).toBe(false);

    const cached = session.getCachedArticle("ed_1")!;
    expect(cached.title).toBe("Restoring Credibility in Banking Governance");
    expect(cached.annotations.some((a) => a.id.startsWith("temp_"))).toBe(false);
    expect(cached.annotations.map((a) => a.id)).toEqual([realId]);
    expect(cached.annotation_count).toBe(1);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(1);
  });

  it("performs surgical item-level rollback for concurrent deleteNotebookAnnotation and updateNotebookAnnotation", async () => {
    const a1 = {
      id: "a1",
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary" as const,
      theme_id: "economy_development",
      note_body: "Note one",
      created_at: "2026-12-04T08:10:00Z",
      updated_at: "2026-12-04T08:10:00Z",
    };
    const a2 = {
      id: "a2",
      article_id: "ed_1",
      paragraph_index: 1,
      start_offset: 18,
      end_offset: 29,
      quote_text: "9.8 percent",
      note_type: "data_stat" as const,
      theme_id: "economy_development",
      note_body: "Note two",
      created_at: "2026-12-04T08:11:00Z",
      updated_at: "2026-12-04T08:11:00Z",
    };
    const ed1 = makeArticle({ id: "ed_1", annotations: [a1, a2], annotation_count: 2 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");
    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    await session.loadNotebook({}, nbKey);

    // Concurrent deletes: a1 fails, a2 succeeds -> a2 must NOT be resurrected
    const del1 = transport.deferNext<void>("deleteAnnotation");
    const del2 = transport.deferNext<void>("deleteAnnotation");

    const pDel1 = session.deleteNotebookAnnotation("a1", nbKey);
    const pDel2 = session.deleteNotebookAnnotation("a2", nbKey);

    expect(session.getCachedNotebook(nbKey)).toEqual([]);
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(0);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);

    await del2.waitUntilCalled();
    del2.resolve(undefined);
    await del1.waitUntilCalled();
    del1.reject(new Error("Delete a1 failed"));

    const [res1, res2] = await Promise.all([pDel1, pDel2]);
    expect(res1.ok).toBe(false);
    expect(res2.ok).toBe(true);
    expect(session.getCachedNotebook(nbKey)?.map((a) => a.id)).toEqual(["a1"]);
    expect(session.getCachedArticle("ed_1")?.annotations.map((a) => a.id)).toEqual(["a1"]);
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(1);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(1);

    // Concurrent updates: reload [a1, a2_fresh], update a1 (fails) and a2_fresh (succeeds) -> a2_fresh edit preserved
    const ed2 = makeArticle({
      id: "ed_2",
      annotations: [
        { ...a1, id: "u1", article_id: "ed_2" },
        { ...a2, id: "u2", article_id: "ed_2" },
      ],
      annotation_count: 2,
    });
    const transport2 = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed2],
    });
    const session2 = createEditorialSession(transport2);
    await session2.getArticle("ed_2");
    await session2.loadNotebook({}, nbKey);

    const upd1 = transport2.deferNext<EditorialAnnotation>("updateAnnotation");
    const upd2 = transport2.deferNext<EditorialAnnotation>("updateAnnotation");
    const pUpd1 = session2.updateNotebookAnnotation("u1", { note_body: "u1 failed edit" }, nbKey);
    const pUpd2 = session2.updateNotebookAnnotation("u2", { note_body: "u2 winning edit" }, nbKey);

    await upd2.waitUntilCalled();
    upd2.resolveDefault();
    await upd1.waitUntilCalled();
    upd1.reject(new Error("Update u1 failed"));

    const [uRes1, uRes2] = await Promise.all([pUpd1, pUpd2]);
    expect(uRes1.ok).toBe(false);
    expect(uRes2.ok).toBe(true);
    expect(session2.getCachedNotebook(nbKey)?.find((a) => a.id === "u1")?.note_body).toBe("Note one");
    expect(session2.getCachedNotebook(nbKey)?.find((a) => a.id === "u2")?.note_body).toBe(
      "u2 winning edit"
    );
    expect(session2.getCachedArticle("ed_2")?.annotations.find((a) => a.id === "u1")?.note_body).toBe(
      "Note one"
    );
    expect(session2.getCachedArticle("ed_2")?.annotations.find((a) => a.id === "u2")?.note_body).toBe(
      "u2 winning edit"
    );
  });

  it("does not clobber concurrent toggleRead when toggleBookmark settles", async () => {
    const ed1 = makeArticle({ id: "ed_1", is_bookmarked: false, is_read: false });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");

    const deferredBookmark = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const deferredRead = transport.deferNext<EditorialArticleDetail>("updateEditorial");

    const pBookmark = session.toggleBookmark("ed_1");
    const pRead = session.toggleRead("ed_1");
    expect(session.getCachedArticle("ed_1")?.is_bookmarked).toBe(true);
    expect(session.getCachedArticle("ed_1")?.is_read).toBe(true);

    // toggleRead settles with is_read: true
    await deferredRead.waitUntilCalled();
    deferredRead.resolve({ ...ed1, is_read: true, is_bookmarked: false });
    await pRead;

    // Older toggleBookmark settles with stale is_read: false -> must NOT clobber is_read
    await deferredBookmark.waitUntilCalled();
    deferredBookmark.resolve({ ...ed1, is_bookmarked: true, is_read: false });
    await pBookmark;

    expect(session.getCachedArticle("ed_1")?.is_bookmarked).toBe(true);
    expect(session.getCachedArticle("ed_1")?.is_read).toBe(true);
    expect(session.getCachedArticleSummary("ed_1")?.is_bookmarked).toBe(true);
    expect(session.getCachedArticleSummary("ed_1")?.is_read).toBe(true);
  });

  it("does not double-decrement feedCache annotation_count when cancelled temp createAnnotation rejects after articleCache eviction", async () => {
    const articles = Array.from({ length: 42 }, (_, i) =>
      makeArticle({
        id: `ed_${i + 1}`,
        title: `Editorial ${i + 1}`,
        annotations:
          i === 0
            ? [
                {
                  id: "ann_1",
                  article_id: "ed_1",
                  paragraph_index: 1,
                  start_offset: 18,
                  end_offset: 29,
                  quote_text: "9.8 percent",
                  note_type: "data_stat",
                  theme_id: "economy_development",
                  note_body: "Initial note",
                  created_at: "2026-12-04T08:10:00Z",
                  updated_at: "2026-12-04T08:10:00Z",
                },
              ]
            : [],
        annotation_count: i === 0 ? 1 : 0,
      })
    );
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles,
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({ limit: 50 }, "feed_all");
    await session.getArticle("ed_1");

    const deferredCreate = transport.deferNext<EditorialAnnotation>("createAnnotation");
    const handle = session.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      note_body: "Cancelled temp note",
    });
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(2);

    // Cancel tempId while createAnnotation is pending -> count returns to 1
    await session.deleteAnnotation("ed_1", handle.tempId);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(1);

    // Evict ed_1 from articleCache (>40 entries)
    for (let i = 2; i <= 42; i++) {
      session.setCachedArticle(articles[i - 1]);
    }
    expect(session.getCachedArticle("ed_1")).toBeNull();

    // Now createAnnotation rejects -> feedCache summary count must remain 1 (NOT 0!)
    await deferredCreate.waitUntilCalled();
    deferredCreate.reject(new Error("Create failed"));
    await handle.promise;
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(1);
  });

  it("does not resurrect annotations deleted while saveEditorialMarkdown is in-flight when save fails (b.2-4)", async () => {
    const ed1 = makeArticle({ id: "ed_1", annotation_count: 1 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");

    const deferredMdSave = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const mdPromise = session.saveEditorialMarkdown("ed_1", {
      title: "Edited Banking Title",
      body_markdown: "Updated paragraph one.\n\nInflation reached 9.8 percent in urban centers.",
    });

    // Delete pre-existing real annotation ann_1 while Markdown save is pending
    const deferredDelete = transport.deferNext<void>("deleteAnnotation");
    const delPromise = session.deleteAnnotation("ed_1", "ann_1");
    expect(session.getCachedArticle("ed_1")?.annotations).toEqual([]);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);

    await deferredDelete.waitUntilCalled();
    deferredDelete.resolve(undefined);
    await delPromise;

    // Now Markdown save fails -> ann_1 MUST NOT be resurrected
    await deferredMdSave.waitUntilCalled();
    deferredMdSave.reject(new Error("409 Conflict"));
    const mdRes = await mdPromise;
    expect(mdRes.ok).toBe(false);

    const cached = session.getCachedArticle("ed_1")!;
    expect(cached.title).toBe("Restoring Credibility in Banking Governance");
    expect(cached.annotations).toEqual([]);
    expect(cached.annotation_count).toBe(0);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);

    // Also verify when deleteAnnotation is still in-flight and articleCache was evicted mid-save
    const articles = Array.from({ length: 42 }, (_, i) =>
      makeArticle({
        id: `evict_${i + 1}`,
        title: `Evict ${i + 1}`,
        annotations:
          i === 0
            ? [
                {
                  id: "ann_evict_1",
                  article_id: "evict_1",
                  paragraph_index: 0,
                  start_offset: 0,
                  end_offset: 9,
                  quote_text: "Resilient",
                  note_type: "vocabulary",
                  theme_id: "economy_development",
                  note_body: "Will be deleted while evicted",
                  created_at: "2026-12-04T08:10:00Z",
                  updated_at: "2026-12-04T08:10:00Z",
                },
              ]
            : [],
        annotation_count: i === 0 ? 1 : 0,
      })
    );
    const transport2 = createInMemoryEditorialTransport({ meta: makeMeta(), articles });
    const session2 = createEditorialSession(transport2);
    await session2.loadFeed({ limit: 50 }, "feed_all");
    await session2.getArticle("evict_1");

    const deferredMd2 = transport2.deferNext<EditorialArticleDetail>("updateEditorial");
    const mdPromise2 = session2.saveEditorialMarkdown("evict_1", {
      title: "Edited Evict Title",
      body_markdown: "Resilient banking oversight requires independent supervision.",
    });

    const deferredDel2 = transport2.deferNext<void>("deleteAnnotation");
    const delPromise2 = session2.deleteAnnotation("evict_1", "ann_evict_1");
    await deferredDel2.waitUntilCalled();

    for (let i = 2; i <= 42; i++) {
      session2.setCachedArticle(articles[i - 1]);
    }
    expect(session2.getCachedArticle("evict_1")).toBeNull();

    await deferredMd2.waitUntilCalled();
    deferredMd2.reject(new Error("Save failed"));
    await mdPromise2;

    expect(session2.getCachedArticle("evict_1")?.annotations).toEqual([]);
    expect(session2.getCachedArticleSummary("evict_1")?.annotation_count).toBe(0);

    deferredDel2.resolve(undefined);
    await delPromise2;
    expect(session2.getCachedArticle("evict_1")?.annotations).toEqual([]);
    expect(session2.getCachedArticleSummary("evict_1")?.annotation_count).toBe(0);
  });

  it("does not resurrect cancelled createAnnotation when saveEditorialMarkdown settles while cleanup delete is in-flight (b.2-2b)", async () => {
    const ed1 = makeArticle({ id: "ed_1", annotations: [], annotation_count: 0 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");

    const deferredCreate = transport.deferNext<EditorialAnnotation>("createAnnotation");
    const createHandle = session.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      note_body: "Cancelled while save pending",
    });

    const deferredMdSave = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const mdPromise = session.saveEditorialMarkdown("ed_1", {
      title: "Edited Banking Title",
      body_markdown:
        "Resilient banking oversight requires independent supervision.\n\nInflation reached 9.8 percent.",
    });

    // Cancel temp annotation while both create and save are pending
    await session.deleteAnnotation("ed_1", createHandle.tempId);
    expect(session.getCachedArticle("ed_1")?.annotations).toEqual([]);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);

    // createAnnotation resolves on server -> cleanup deleteAnnotation starts and stays in-flight
    const deferredCleanupDelete = transport.deferNext<void>("deleteAnnotation");
    await deferredCreate.waitUntilCalled();
    deferredCreate.resolveDefault();
    await deferredCleanupDelete.waitUntilCalled();

    // saveEditorialMarkdown settles with stale server snapshot still containing ann_mem_1
    await deferredMdSave.waitUntilCalled();
    deferredMdSave.resolveDefault();
    const mdRes = await mdPromise;
    expect(mdRes.ok).toBe(true);

    // ann_mem_1 MUST NOT reappear in articleCache or feedCache
    expect(session.getCachedArticle("ed_1")?.annotations).toEqual([]);
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(0);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);

    deferredCleanupDelete.resolve(undefined);
    const createRes = await createHandle.promise;
    expect(createRes.cancelled).toBe(true);
    expect(session.getCachedArticle("ed_1")?.annotations).toEqual([]);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);
  });

  it("leaves notebookCache uncached rather than poisoning with [snapshot] when delete fails after cache clear (a.3-4)", async () => {
    const a1: EditorialAnnotation = {
      id: "a1",
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      theme_id: "economy_development",
      note_body: "Note one",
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
      note_body: "Note two",
      created_at: "2026-12-04T08:11:00Z",
      updated_at: "2026-12-04T08:11:00Z",
    };
    const ed1 = makeArticle({ id: "ed_1", annotations: [a1, a2], annotation_count: 2 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.getArticle("ed_1");
    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    await session.loadNotebook({}, nbKey);

    const deferredDel = transport.deferNext<void>("deleteAnnotation");
    const delPromise = session.deleteNotebookAnnotation("a1", nbKey);
    await deferredDel.waitUntilCalled();

    session.invalidateNotebookCaches();
    expect(session.getCachedNotebook(nbKey)).toBeNull();

    deferredDel.reject(new Error("Delete failed"));
    const res = await delPromise;
    expect(res.ok).toBe(false);

    // Must remain uncached (null), NOT poisoned with a truncated [a1] array
    expect(session.getCachedNotebook(nbKey)).toBeNull();
    expect(session.getCachedArticle("ed_1")?.annotations.map((a) => a.id)).toEqual(["a1", "a2"]);
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(2);
  });

  it("does not resurrect deleted notes in EssayNotebook UI or notebookCache when loadNotebook races with deleteNotebookAnnotation (a.3-4d, a.3-4e)", async () => {
    const baseAnn = (id: string, quote: string, body: string): EditorialAnnotation => ({
      id,
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: quote.length,
      quote_text: quote,
      note_type: "vocabulary",
      theme_id: "economy_development",
      note_body: body,
      created_at: "2026-12-04T08:10:00Z",
      updated_at: "2026-12-04T08:10:00Z",
    });
    const a1 = baseAnn("a1", "Alpha quote", "Alpha note");
    const a2 = baseAnn("a2", "Beta quote", "Beta note");
    const a3 = baseAnn("a3", "Gamma quote", "Gamma note");
    const ed1 = makeArticle({ id: "ed_1", annotations: [a1, a2, a3], annotation_count: 3 });

    // (a.3-4d) Mounted EssayNotebook: concurrent delete a1 & a2 -> cache cleared -> a1 fails -> loadNotebook while a2 DELETE in-flight
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = setEditorialTransport(transport);
    render(EssayNotebook, { onOpenArticle: () => {} });

    await waitFor(() => {
      expect(screen.getByText("Alpha quote")).toBeTruthy();
      expect(screen.getByText("Beta quote")).toBeTruthy();
      expect(screen.getByText("Gamma quote")).toBeTruthy();
    });

    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    const delA1 = transport.deferNext<void>("deleteAnnotation");
    const delA2 = transport.deferNext<void>("deleteAnnotation");

    await fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]);
    await fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await delA1.waitUntilCalled();

    await fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]);
    await fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await delA2.waitUntilCalled();

    session.invalidateNotebookCaches();

    // Defer the recovery loadNotebook triggered by a1 failing so we can return stale [a1, a2, a3]
    const recoveryList = transport.deferNext("listAnnotations");
    delA1.reject(new Error("Delete a1 failed"));
    await recoveryList.waitUntilCalled();
    recoveryList.resolve({
      total: 3,
      annotations: [
        {
          ...a1,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
        {
          ...a2,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
        {
          ...a3,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });

    await waitFor(() => {
      expect(screen.getByText("Alpha quote")).toBeTruthy();
      expect(screen.getByText("Gamma quote")).toBeTruthy();
      expect(screen.queryByText("Beta quote")).toBeNull();
    });
    expect(session.getCachedNotebook(nbKey)?.map((n) => n.id)).toEqual(["a1", "a3"]);

    delA2.resolve(undefined);
    await waitFor(() => {
      expect(screen.queryByText("Beta quote")).toBeNull();
      expect(session.getCachedNotebook(nbKey)?.map((n) => n.id)).toEqual(["a1", "a3"]);
    });

    // (a.3-4e) Single deleteNotebookAnnotation / deleteAnnotation / cancelled createAnnotation vs in-flight loadNotebook
    const transport2 = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [makeArticle({ id: "ed_1", annotations: [a1, a2], annotation_count: 2 })],
    });
    const session2 = createEditorialSession(transport2);
    const nbKey2 = session2.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    await session2.loadNotebook({}, nbKey2);

    // Case 1: deleteNotebookAnnotation(a1) in-flight while loadNotebook fetches stale [a1, a2]
    const delSingle = transport2.deferNext<void>("deleteAnnotation");
    const pDelSingle = session2.deleteNotebookAnnotation("a1", nbKey2);
    await delSingle.waitUntilCalled();

    const loadStale = transport2.deferNext("listAnnotations");
    const pLoad = session2.loadNotebook({}, nbKey2);
    await loadStale.waitUntilCalled();

    // Complete DELETE a1 while loadNotebook is in-flight, then resolve stale listAnnotations
    delSingle.resolveDefault();
    await pDelSingle;
    loadStale.resolve({
      total: 2,
      annotations: [
        {
          ...a1,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
        {
          ...a2,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });
    const loadedItems = await pLoad;
    expect(loadedItems.map((n) => n.id)).toEqual(["a2"]);
    expect(session2.getCachedNotebook(nbKey2)?.map((n) => n.id)).toEqual(["a2"]);

    // Case 2: deleteAnnotation(ed_1, a2) in-flight while loadNotebook resolves with stale [a2]
    await session2.getArticle("ed_1");
    const delReader = transport2.deferNext<void>("deleteAnnotation");
    const pDelReader = session2.deleteAnnotation("ed_1", "a2");
    await delReader.waitUntilCalled();

    const loadStale2 = transport2.deferNext("listAnnotations");
    const pLoad2 = session2.loadNotebook({}, nbKey2);
    await loadStale2.waitUntilCalled();
    loadStale2.resolve({
      total: 1,
      annotations: [
        {
          ...a2,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });
    const loadedItems2 = await pLoad2;
    expect(loadedItems2).toEqual([]);
    delReader.resolveDefault();
    await pDelReader;
    expect(session2.getCachedNotebook(nbKey2)).toEqual([]);

    // Case 3: cancelled createAnnotation cleanup delete settles while loadNotebook is in-flight
    const deferredCreate = transport2.deferNext<EditorialAnnotation>("createAnnotation");
    const createHandle = session2.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      note_body: "Cancelled temp",
    });
    await session2.deleteAnnotation("ed_1", createHandle.tempId);
    const deferredCleanupDel = transport2.deferNext<void>("deleteAnnotation");
    await deferredCreate.waitUntilCalled();
    deferredCreate.resolveDefault();
    await deferredCleanupDel.waitUntilCalled();

    const loadStale3 = transport2.deferNext("listAnnotations");
    const pLoad3 = session2.loadNotebook({}, nbKey2);
    await loadStale3.waitUntilCalled();

    const createdId = transport2.getArticlesSnapshot()[0].annotations[0].id;
    const createdAnn = transport2.getArticlesSnapshot()[0].annotations[0];
    deferredCleanupDel.resolveDefault();
    await createHandle.promise;

    loadStale3.resolve({
      total: 1,
      annotations: [
        {
          ...createdAnn,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });
    const loadedItems3 = await pLoad3;
    expect(loadedItems3.some((n) => n.id === createdId)).toBe(false);
    expect(session2.getCachedNotebook(nbKey2)).toEqual([]);
  });

  it("preserves optimistic and settled updateNotebookAnnotation edits across concurrent loadNotebook", async () => {
    const a1: EditorialAnnotation = {
      id: "a1",
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      theme_id: "economy_development",
      note_body: "Original body",
      created_at: "2026-12-04T08:10:00Z",
      updated_at: "2026-12-04T08:10:00Z",
    };
    const ed1 = makeArticle({ id: "ed_1", annotations: [a1], annotation_count: 1 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    await session.loadNotebook({}, nbKey);

    // 1) loadNotebook settles with stale server note while updateNotebookAnnotation is in-flight
    const deferredUpd = transport.deferNext<EditorialAnnotation>("updateAnnotation");
    const pUpd = session.updateNotebookAnnotation("a1", { note_body: "Optimistic edit" }, nbKey);
    await deferredUpd.waitUntilCalled();

    const staleLoad = transport.deferNext("listAnnotations");
    const pLoad = session.loadNotebook({}, nbKey);
    await staleLoad.waitUntilCalled();
    staleLoad.resolve({
      total: 1,
      annotations: [
        {
          ...a1,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });
    const loadedDuringEdit = await pLoad;
    expect(loadedDuringEdit[0].note_body).toBe("Optimistic edit");
    expect(session.getCachedNotebook(nbKey)?.[0].note_body).toBe("Optimistic edit");

    // Failed edit still rolls back cleanly
    deferredUpd.reject(new Error("Update failed"));
    const failRes = await pUpd;
    expect(failRes.ok).toBe(false);
    expect(session.getCachedNotebook(nbKey)?.[0].note_body).toBe("Original body");

    // 2) updateNotebookAnnotation settles while loadNotebook is in-flight with stale snapshot
    const staleLoad2 = transport.deferNext("listAnnotations");
    const pLoad2 = session.loadNotebook({}, nbKey);
    await staleLoad2.waitUntilCalled();

    const updRes = await session.updateNotebookAnnotation(
      "a1",
      { note_body: "Settled winning edit" },
      nbKey
    );
    expect(updRes.ok).toBe(true);

    staleLoad2.resolve({
      total: 1,
      annotations: [
        {
          ...a1,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });
    const loadedAfterEdit = await pLoad2;
    expect(loadedAfterEdit[0].note_body).toBe("Settled winning edit");
    expect(session.getCachedNotebook(nbKey)?.[0].note_body).toBe("Settled winning edit");
  });

  it("does not resurrect a deleted editorial when in-flight saveEditorialMarkdown, getArticle, or toggleRead settles after deleteEditorial", async () => {
    const ed1 = makeArticle({ id: "ed_1" });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");

    // Case 1: saveEditorialMarkdown in-flight -> deleteEditorial succeeds -> save resolves -> NOT resurrected
    const deferredSave1 = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const pSave1 = session.saveEditorialMarkdown("ed_1", {
      title: "Zombie Title",
      body_markdown: "Zombie body text.",
    });
    await deferredSave1.waitUntilCalled();

    await session.deleteEditorial("ed_1");
    expect(session.getCachedArticle("ed_1")).toBeNull();
    expect(session.getCachedArticleSummary("ed_1")).toBeNull();

    deferredSave1.resolve({ ...ed1, title: "Zombie Title" });
    const saveRes1 = await pSave1;
    expect(saveRes1.ok).toBe(false);
    expect(saveRes1.stale).toBe(true);
    expect(session.getCachedArticle("ed_1")).toBeNull();
    expect(session.getCachedArticleSummary("ed_1")).toBeNull();

    // Case 2: saveEditorialMarkdown in-flight -> deleteEditorial succeeds -> save rejects -> NOT resurrected
    const ed2 = makeArticle({ id: "ed_2", title: "Second Essay" });
    const transport2 = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed2],
    });
    const session2 = createEditorialSession(transport2);
    await session2.loadFeed({}, "feed_all");
    await session2.getArticle("ed_2");

    const deferredSave2 = transport2.deferNext<EditorialArticleDetail>("updateEditorial");
    const pSave2 = session2.saveEditorialMarkdown("ed_2", {
      title: "Edited Two",
      body_markdown: "Edited body two.",
    });
    await deferredSave2.waitUntilCalled();

    const deferredRead = transport2.deferNext<EditorialArticleDetail>("updateEditorial");
    const pRead = session2.toggleRead("ed_2");
    await deferredRead.waitUntilCalled();

    await session2.deleteEditorial("ed_2");
    deferredSave2.reject(new Error("404 Not Found"));
    deferredRead.reject(new Error("404 Not Found"));

    const [saveRes2, readRes] = await Promise.all([pSave2, pRead]);
    expect(saveRes2.ok).toBe(false);
    expect(saveRes2.stale).toBe(true);
    expect(readRes.ok).toBe(false);
    expect(readRes.stale).toBe(true);
    expect(session2.getCachedArticle("ed_2")).toBeNull();
    expect(session2.getCachedArticleSummary("ed_2")).toBeNull();
    expect(session2.getCachedFeed("feed_all")?.articles).toEqual([]);

    // Case 3: getArticle in-flight while deleteEditorial succeeds -> rejects and does not cache
    const ed3 = makeArticle({ id: "ed_3", title: "Third Essay" });
    const transport3 = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed3],
    });
    const session3 = createEditorialSession(transport3);
    const deferredGet = transport3.deferNext<EditorialArticleDetail>("getEditorial");
    const pGet = session3.getArticle("ed_3");
    await deferredGet.waitUntilCalled();

    await session3.deleteEditorial("ed_3");
    deferredGet.resolve(ed3);
    await expect(pGet).rejects.toThrow("Editorial was deleted");
    expect(session3.getCachedArticle("ed_3")).toBeNull();
  });
});

describe("createHttpEditorialTransport contract", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("serializes query params, maps 409 conflicts, handles 204 deletes, and extracts detail/message errors", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith("./api/editorials?")) {
        return new Response(JSON.stringify({ total: 0, articles: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "./api/editorials/refresh") {
        return new Response(
          JSON.stringify({ detail: "Editorial refresh or grading already in progress" }),
          { status: 409, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url === "./api/editorials/grade") {
        return new Response(JSON.stringify({ detail: "Busy" }), {
          status: 409,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "./api/annotations/ann_1") {
        return new Response(null, { status: 204 });
      }
      if (url === "./api/editorials/missing_detail") {
        return new Response(JSON.stringify({ detail: "Article missing" }), {
          status: 404,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "./api/editorials/missing_msg") {
        return new Response(JSON.stringify({ message: "Gateway error" }), {
          status: 502,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response("Plain error", { status: 500 });
    });

    vi.stubGlobal("fetch", fetchMock);
    const transport = createHttpEditorialTransport();

    await transport.listEditorials({
      scope: "bangladesh",
      q: "",
      theme: undefined,
      limit: 30,
    });
    expect(fetchMock.mock.calls[0][0]).toBe("./api/editorials?scope=bangladesh&limit=30");

    expect(
      transport.buildExportMarkdownUrl({ theme: "economy_development", q: "" })
    ).toBe("./api/annotations/export.md?theme=economy_development");

    expect(await transport.refreshEditorials()).toEqual({ started: false, conflict: true });
    expect(await transport.triggerGrading()).toEqual({ started: false, conflict: true });
    await expect(transport.deleteAnnotation("ann_1")).resolves.toBeUndefined();

    await expect(transport.getEditorial("missing_detail")).rejects.toThrow("Article missing");
    await expect(transport.getEditorial("missing_msg")).rejects.toThrow("Gateway error");
    await expect(transport.getEditorial("plain_500")).rejects.toThrow(
      "Failed to load editorial (500)"
    );
  });
});
