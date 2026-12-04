import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../src/App.svelte";
import { clearEditorialCaches } from "../src/lib/editorialCache";
import type {
  EditorialAnnotation,
  EditorialArticleDetail,
  EditorialsMeta,
  NotebookAnnotationItem,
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

function makeArticles(): EditorialArticleDetail[] {
  return [
    {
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
    },
  ];
}

function createApiMock(options: { localMode?: boolean } = {}) {
  const localMode = options.localMode ?? true;
  const digest = makeDigest();
  const meta = makeMeta();
  let articles = makeArticles();
  let annSeq = 2;
  let manualSeq = 2;

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const rawUrl = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const parsedUrl = new URL(rawUrl, "http://localhost");
    const pathname = parsedUrl.pathname;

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

    if (!localMode) {
      return new Response("Not Found", { status: 404 });
    }

    if (pathname.endsWith("/api/editorials/meta")) {
      return new Response(JSON.stringify(meta), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    if (pathname.endsWith("/api/editorials/grade") && method === "POST") {
      meta.llm_graded_count = meta.total_articles_count ?? 1;
      articles = articles.map((a) =>
        a.grade
          ? {
              ...a,
              grade: {
                ...a.grade,
                grading_source: "llm",
                grading_model: "gemini-4-neon",
              },
            }
          : a
      );
      return new Response(JSON.stringify({ started: true }), {
        status: 202,
        headers: { "Content-Type": "application/json" },
      });
    }

    if (pathname.endsWith("/api/editorials/manual") && method === "POST") {
      const body = JSON.parse(String(init?.body ?? "{}"));
      const paragraphs = String(body.body_text ?? "")
        .split(/\n\s*\n/)
        .map((p: string) => p.trim())
        .filter(Boolean);
      const created: EditorialArticleDetail = {
        id: `manual_${manualSeq++}`,
        source_id: "manual",
        source_name: body.source_name,
        scope: body.scope ?? "bangladesh",
        language: body.language ?? "en",
        url: body.url ?? null,
        title: body.title,
        author: body.author ?? null,
        published_at: "2026-12-04T09:00:00Z",
        fetched_at: "2026-12-04T09:00:00Z",
        word_count: paragraphs.join(" ").split(/\s+/).length,
        reading_time_min: 1,
        summary: paragraphs[0] ?? "",
        themes: body.themes ?? [],
        is_manual: true,
        is_read: false,
        is_bookmarked: false,
        annotation_count: 0,
        paragraphs,
        annotations: [],
      };
      articles = [created, ...articles];
      return new Response(JSON.stringify(created), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      });
    }

    if (pathname.endsWith("/api/editorials") && method === "GET") {
      const scopeFilter = parsedUrl.searchParams.get("scope");
      const themeFilter = parsedUrl.searchParams.get("theme");
      const priorityFilter = parsedUrl.searchParams.get("priority");
      const authorFilter = parsedUrl.searchParams.get("author_type");
      const modeFilter = parsedUrl.searchParams.get("analytical_mode");
      const paperFilter = parsedUrl.searchParams.get("bcs_paper");
      const bookmarkedFilter = parsedUrl.searchParams.get("bookmarked");
      const qFilter = parsedUrl.searchParams.get("q")?.toLowerCase();
      const filtered = articles.filter((a) => {
        if (scopeFilter && a.scope !== scopeFilter) return false;
        if (themeFilter && !a.themes.includes(themeFilter)) return false;
        if (priorityFilter && a.grade?.priority_tier !== priorityFilter) return false;
        if (authorFilter && a.grade?.author_type !== authorFilter) return false;
        if (modeFilter && a.grade?.analytical_mode !== modeFilter) return false;
        if (paperFilter && !(a.grade?.bcs_papers ?? []).includes(paperFilter as never)) return false;
        if (bookmarkedFilter === "true" && !a.is_bookmarked) return false;
        if (
          qFilter &&
          !a.title.toLowerCase().includes(qFilter) &&
          !a.summary.toLowerCase().includes(qFilter)
        ) {
          return false;
        }
        return true;
      });
      const summaries = filtered.map(({ paragraphs: _p, annotations: _a, ...rest }) => rest);
      return new Response(JSON.stringify({ total: summaries.length, articles: summaries }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    const editorialMatch = pathname.match(/\/api\/editorials\/([^/]+)$/);
    if (editorialMatch) {
      const id = decodeURIComponent(editorialMatch[1]);
      const idx = articles.findIndex((a) => a.id === id);
      if (idx === -1) return new Response("Not Found", { status: 404 });

      if (method === "GET") {
        return new Response(JSON.stringify(articles[idx]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (method === "PATCH") {
        const patch = JSON.parse(String(init?.body ?? "{}"));
        const nextParagraphs =
          typeof patch.body_markdown === "string"
            ? patch.body_markdown
                .split(/\n\s*\n/)
                .map((p: string) => p.trim())
                .filter(Boolean)
            : articles[idx].paragraphs;
        articles[idx] = {
          ...articles[idx],
          ...patch,
          paragraphs: nextParagraphs,
        };
        return new Response(JSON.stringify(articles[idx]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (method === "DELETE") {
        articles = articles.filter((a) => a.id !== id);
        return new Response(null, { status: 204 });
      }
    }

    if (pathname.endsWith("/api/annotations") && method === "GET") {
      const themeFilter = parsedUrl.searchParams.get("theme");
      const typeFilter = parsedUrl.searchParams.get("note_type");
      const qFilter = parsedUrl.searchParams.get("q")?.toLowerCase();

      const items: NotebookAnnotationItem[] = [];
      for (const art of articles) {
        for (const ann of art.annotations) {
          if (themeFilter && ann.theme_id !== themeFilter) continue;
          if (typeFilter && ann.note_type !== typeFilter) continue;
          if (
            qFilter &&
            !ann.quote_text.toLowerCase().includes(qFilter) &&
            !ann.note_body.toLowerCase().includes(qFilter) &&
            !art.title.toLowerCase().includes(qFilter)
          ) {
            continue;
          }
          items.push({
            ...ann,
            article_title: art.title,
            source_name: art.source_name,
            scope: art.scope,
            published_at: art.published_at,
            article_url: art.url,
          });
        }
      }
      return new Response(JSON.stringify({ total: items.length, annotations: items }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }

    if (pathname.endsWith("/api/annotations") && method === "POST") {
      const body = JSON.parse(String(init?.body ?? "{}"));
      const art = articles.find((a) => a.id === body.article_id);
      if (!art) return new Response("Not Found", { status: 404 });
      const created: EditorialAnnotation = {
        id: `ann_${annSeq++}`,
        article_id: body.article_id,
        paragraph_index: body.paragraph_index,
        start_offset: body.start_offset,
        end_offset: body.end_offset,
        quote_text: body.quote_text,
        note_type: body.note_type,
        theme_id: body.theme_id ?? null,
        note_body: body.note_body ?? "",
        created_at: "2026-12-04T09:15:00Z",
        updated_at: "2026-12-04T09:15:00Z",
      };
      art.annotations = [...art.annotations, created];
      art.annotation_count = art.annotations.length;
      return new Response(JSON.stringify(created), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      });
    }

    const annMatch = pathname.match(/\/api\/annotations\/([^/]+)$/);
    if (annMatch) {
      const annId = decodeURIComponent(annMatch[1]);
      for (const art of articles) {
        const idx = art.annotations.findIndex((a) => a.id === annId);
        if (idx === -1) continue;
        if (method === "PATCH") {
          const patch = JSON.parse(String(init?.body ?? "{}"));
          art.annotations[idx] = {
            ...art.annotations[idx],
            ...patch,
            updated_at: "2026-12-04T09:20:00Z",
          };
          return new Response(JSON.stringify(art.annotations[idx]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (method === "DELETE") {
          art.annotations = art.annotations.filter((a) => a.id !== annId);
          art.annotation_count = art.annotations.length;
          return new Response(null, { status: 204 });
        }
      }
      return new Response("Not Found", { status: 404 });
    }

    return new Response("Not Found", { status: 404 });
  });

  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("BCS Editorial Reader & Essay Notebook integration", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    clearEditorialCaches();
    localStorage.clear();
    sessionStorage.clear();
    if (typeof window !== "undefined") {
      window.history.replaceState(null, "", "#");
    }
  });

  it("shows static-mode notice in BCS Editorials and Essay Notebook when /api/status 404s", async () => {
    createApiMock({ localMode: false });
    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "BCS Editorials" }));
    expect(screen.getByText(/requires local mode/i)).toBeTruthy();
    expect(screen.getByText(/bdnews serve/i)).toBeTruthy();

    await fireEvent.click(screen.getByRole("tab", { name: "Essay Notebook" }));
    expect(screen.getByText(/Essay Notebook requires local mode/i)).toBeTruthy();
  });

  it("switches workspaces, opens EditorialReader, creates via word/sentence toggle, edits & deletes notes", async () => {
    const fetchMock = createApiMock({ localMode: true });
    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    // Switch to BCS Editorials
    await fireEvent.click(screen.getByRole("tab", { name: "BCS Editorials" }));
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

    // Existing highlight rendered as <mark> without {@html}
    const existingMark = document.querySelector('mark[data-annotation-id="ann_1"]');
    expect(existingMark?.textContent).toBe("9.8 percent");

    // Click plain text in paragraph 0 -> opens Word mode, switch to Sentence, save POST /api/annotations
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

    // Verify POST /api/annotations was called
    expect(
      fetchMock.mock.calls.some(
        ([url, reqInit]) =>
          String(url).includes("/api/annotations") &&
          (reqInit?.method ?? "GET").toUpperCase() === "POST"
      )
    ).toBe(true);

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
    createApiMock({ localMode: true });
    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "BCS Editorials" }));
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
    createApiMock({ localMode: true });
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
      const exportLink = screen.getByRole("link", {
        name: /Export Markdown/i,
      }) as HTMLAnchorElement;
      expect(exportLink.getAttribute("href")).toBe(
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
    const digest = makeDigest();
    const meta = makeMeta();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const pathname = new URL(String(input), "http://localhost").pathname;
        if (pathname.endsWith("/data/digest.json")) {
          return new Response(JSON.stringify(digest), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (pathname.endsWith("/api/status")) {
          return new Response(
            JSON.stringify({
              mode: "local",
              refreshing: false,
              stage: "idle",
              stage_detail: null,
              last_run_at: null,
              last_error: null,
              llm_enabled: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (pathname.endsWith("/api/editorials/meta")) {
          return new Response(JSON.stringify(meta), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (pathname.endsWith("/api/editorials")) {
          return new Response(JSON.stringify({ total: 0, articles: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("Not Found", { status: 404 });
      })
    );

    render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "BCS Editorials" }));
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
    const fetchMock = createApiMock({ localMode: true });
    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "BCS Editorials" }));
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
      expect(
        fetchMock.mock.calls.some(
          ([url, reqInit]) =>
            String(url).includes("/api/editorials/grade") &&
            (reqInit?.method ?? "GET").toUpperCase() === "POST"
        )
      ).toBe(true);
    });

    // Open EditorialReader and verify BCS Evaluation Summary card
    await fireEvent.click(screen.getByText("Restoring Credibility in Banking Governance"));
    const evalCard = await screen.findByLabelText("BCS Evaluation Summary");
    expect(within(evalCard).getByText(/Must Read · 86\/100/)).toBeTruthy();
    expect(within(evalCard).getByText(/BD 92 · Global 54/)).toBeTruthy();
  });

  it("retains open editorial, serif font, and font size across page refresh, and supports Markdown rendering + editing", async () => {
    const mockFetch = createApiMock({ localMode: true });
    // Pre-populate article with Markdown heading, bold, and italic
    const firstRender = render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "BCS Editorials" }));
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

    // Verify PATCH /api/editorials/ed_1 was sent with body_markdown
    expect(
      mockFetch.mock.calls.some(
        ([url, reqInit]) =>
          String(url).includes("/api/editorials/ed_1") &&
          (reqInit?.method ?? "GET").toUpperCase() === "PATCH" &&
          String(reqInit?.body ?? "").includes("body_markdown")
      )
    ).toBe(true);
  });

  it("preserves Markdown textarea scroll position when formatting buttons like H1 and Bold are clicked", async () => {
    createApiMock({ localMode: true });
    render(App);

    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "BCS Editorials" }));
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
    const digest = makeDigest();
    const meta = makeMeta();
    const articles = makeArticles();

    let resolveCreate!: (res: Response) => void;
    let rejectBookmarkPatch!: (err: Error) => void;
    const deletedIds: string[] = [];
    const getDetailCalls: string[] = [];

    const mockFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const pathname = url.pathname;
      const method = (init?.method ?? "GET").toUpperCase();

      if (pathname.endsWith("/data/digest.json")) {
        return new Response(JSON.stringify(digest), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (pathname.endsWith("/api/status")) {
        return new Response(
          JSON.stringify({
            mode: "local",
            refreshing: false,
            stage: "idle",
            stage_detail: null,
            last_run_at: "2026-12-04T14:00:00+06:00",
            last_error: null,
            llm_enabled: false,
            database_backend: "postgres",
            database_ok: true,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (pathname.endsWith("/api/editorials/meta")) {
        return new Response(JSON.stringify(meta), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (pathname.endsWith("/api/editorials") && method === "GET") {
        return new Response(
          JSON.stringify({ total: articles.length, articles }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (pathname.endsWith("/api/editorials/ed_1") && method === "GET") {
        getDetailCalls.push(pathname);
        return new Response(JSON.stringify(articles[0]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (pathname.endsWith("/api/editorials/ed_1") && method === "PATCH") {
        return await new Promise<Response>((_, reject) => {
          rejectBookmarkPatch = reject;
        });
      }
      if (pathname.endsWith("/api/annotations") && method === "POST") {
        return await new Promise<Response>((resolve) => {
          resolveCreate = resolve;
        });
      }
      if (pathname.includes("/api/annotations/") && method === "DELETE") {
        const annId = pathname.split("/").pop() || "";
        deletedIds.push(annId);
        return new Response(null, { status: 204 });
      }
      return new Response("Not Found", { status: 404 });
    });
    vi.stubGlobal("fetch", mockFetch);

    render(App);
    await waitFor(() => {
      expect(screen.getByText("News Headline Sample")).toBeTruthy();
    });

    await fireEvent.click(screen.getByRole("tab", { name: "BCS Editorials" }));
    await waitFor(() => {
      expect(screen.getByText("Restoring Credibility in Banking Governance")).toBeTruthy();
    });

    // 1. Hovering prefetches detail before click
    const card = document.querySelector(".editorial-card") as HTMLElement;
    await fireEvent.mouseEnter(card);
    await waitFor(() => {
      expect(getDetailCalls.length).toBeGreaterThanOrEqual(1);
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

    rejectBookmarkPatch(new Error("Network offline"));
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

    // Delete that optimistic note BEFORE POST /api/annotations resolves
    const sidebar = screen.getByLabelText("Editorial notes and highlights");
    const deleteButtons = within(sidebar).getAllByRole("button", { name: "Delete" });
    await fireEvent.click(deleteButtons[0]);
    await fireEvent.click(within(sidebar).getByRole("button", { name: "Confirm" }));

    expect(within(sidebar).queryByText("Optimistic banking note before server responds.")).toBeNull();
    expect(deletedIds).toEqual([]);

    // Now resolve the delayed POST -> client must automatically DELETE the real server ID!
    const createdPayload: EditorialAnnotation = {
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
    };
    resolveCreate(
      new Response(JSON.stringify(createdPayload), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      })
    );

    await waitFor(() => {
      expect(deletedIds).toContain("ann_deferred_99");
    });
  });
});
