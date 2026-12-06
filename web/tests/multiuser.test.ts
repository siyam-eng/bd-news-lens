import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../src/App.svelte";
import { resetAuthState } from "../src/lib/auth";
import {
  clearEditorialCaches,
  resetEditorialSession,
} from "../src/lib/editorialSession";
import type {
  AdminUserSummary,
  EditorialAnnotation,
  EditorialArticleDetail,
  EditorialArticleSummary,
  EditorialsMeta,
  UserProfile,
} from "../src/lib/editorialTypes";
import type { DigestV1 } from "../src/lib/types";
import {
  VISITOR_ANNOTATIONS_KEY,
  VISITOR_STUDY_STATE_KEY,
  createVisitorAnnotation,
  getVisitorAnnotations,
  getVisitorStudyStateMap,
  hasVisitorLocalData,
  renderNotebookMarkdownClient,
  setVisitorStudyState,
} from "../src/lib/visitorStore";

const mockNeonState = vi.hoisted(() => {
  const adapter = {
    getSession: vi.fn(async (): Promise<{ data: unknown }> => ({ data: null })),
    signUp: {
      email: vi.fn(async () => ({ data: { user: { id: "u_member_1" } }, error: null })),
    },
    signIn: {
      email: vi.fn(async () => ({ data: { user: { id: "u_member_1" } }, error: null })),
    },
    signOut: vi.fn(async () => ({ data: null, error: null })),
    emailOtp: {
      sendVerificationOtp: vi.fn(async () => ({ data: null, error: null })),
      resetPassword: vi.fn(async () => ({ data: null, error: null })),
    },
    changePassword: vi.fn(async () => ({ data: null, error: null })),
    deleteUser: vi.fn(async () => ({ data: null, error: null })),
  };
  const getJWTToken = vi.fn(async () => "eyJhbGciOiJFZERTQSJ9.eyJleHAiOjk5OTk5OTk5OTl9.sig");
  return { adapter, getJWTToken };
});

vi.mock("@neon/auth", () => ({
  createInternalNeonAuth: () => mockNeonState,
}));

vi.mock("@neon/auth/vanilla/adapters", () => ({
  BetterAuthVanillaAdapter: () => ({}),
}));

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
      articles_in_window: 2,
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
        articles_found: 2,
        new_articles: 2,
        latency_ms: 120,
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
        headline_en: "Public News Story",
        headline_bn: "জনপ্রিয় সংবাদ",
        summary_en: "News summary.",
        summary_bn: "সংবাদ সারসংক্ষেপ।",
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
        articles: [
          {
            id: "news_1",
            source_id: "prothom_alo",
            source_name: "Prothom Alo",
            source_name_bn: "প্রথম আলো",
            homepage_rank: 1,
            language: "en",
            perspective: "mainstream_liberal",
            url: "https://en.prothomalo.com/story-1",
            title: "Public News Story",
            published_at: "2026-12-04T07:30:00Z",
            snippet: "Snippet.",
          },
        ],
      },
    ],
  };
}

function makeMeta(overrides: Partial<EditorialsMeta> = {}): EditorialsMeta {
  return {
    themes: [
      {
        id: "economy_ldc",
        label: "Economy & LDC",
        description: "Macroeconomy, fiscal space, trade",
        color: "#0f766e",
      },
    ],
    sources: [
      {
        id: "daily_star_editorial",
        name: "The Daily Star Editorial",
        scope: "bangladesh",
        language: "en",
        enabled: true,
        last_status: "ok",
        last_articles_found: 5,
        last_new_articles: 1,
        last_latency_ms: 140,
        last_error: null,
      },
    ],
    last_run_at: "2026-12-04T08:00:00Z",
    last_error: null,
    refreshing: false,
    grading: false,
    llm_grading_available: true,
    llm_graded_count: 1,
    total_articles_count: 2,
    last_grade_error: null,
    ...overrides,
  };
}

function makeSharedArticle(): EditorialArticleDetail {
  return {
    id: "shared_1",
    source_id: "daily_star_editorial",
    source_name: "The Daily Star Editorial",
    scope: "bangladesh",
    language: "en",
    url: "https://www.thedailystar.net/opinion/editorial/news/shared-1",
    title: "Climate Adaptation Finance",
    author: "Editorial Board",
    published_at: "2026-12-04T06:00:00Z",
    fetched_at: "2026-12-04T06:30:00Z",
    word_count: 120,
    reading_time_min: 1,
    summary: "Bangladesh requires adaptation grants before LDC graduation.",
    themes: ["economy_ldc"],
    owner_user_id: null,
    is_personal: false,
    is_manual: false,
    is_read: false,
    is_bookmarked: false,
    annotation_count: 0,
    grade: null,
    paragraphs: [
      "Bangladesh requires predictable adaptation grants to safeguard coastal infrastructure.",
      "Fiscal space remains constrained by low tax-to-GDP mobilization.",
    ],
    annotations: [],
  };
}

function makePersonalArticle(ownerUserId: string): EditorialArticleDetail {
  return {
    id: "pers_1",
    source_id: "manual",
    source_name: "Personal Study Note",
    scope: "bangladesh",
    language: "en",
    url: null,
    title: "My Personal BCS Draft Essay",
    author: "Nadia Rahman",
    published_at: "2026-12-04T07:00:00Z",
    fetched_at: "2026-12-04T07:00:00Z",
    word_count: 80,
    reading_time_min: 1,
    summary: "Private study notes on LDC trade transition.",
    themes: ["economy_ldc"],
    owner_user_id: ownerUserId,
    is_personal: true,
    is_manual: true,
    is_read: false,
    is_bookmarked: false,
    annotation_count: 0,
    grade: null,
    paragraphs: [
      "Export diversification reduces tariff cliff risks after 2026.",
    ],
    annotations: [],
  };
}

function toSummary(detail: EditorialArticleDetail): EditorialArticleSummary {
  const { paragraphs: _p, annotations: _a, ...rest } = detail;
  return rest;
}

function makeUser(overrides: Partial<UserProfile> = {}): UserProfile {
  return {
    user_id: "u_member_1",
    email: "nadia@example.com",
    display_name: "Nadia Rahman",
    bio: "BCS 47th Aspirant",
    study_focus: "47th BCS Written",
    role: "member",
    is_active: true,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function selectTextInParagraph(paragraphEl: Element, textToSelect: string): void {
  const walker = document.createTreeWalker(paragraphEl, NodeFilter.SHOW_TEXT);
  let targetNode: Text | null = null;
  let current = walker.nextNode();
  while (current) {
    if (current.nodeValue?.includes(textToSelect)) {
      targetNode = current as Text;
      break;
    }
    current = walker.nextNode();
  }
  if (!targetNode || !targetNode.nodeValue) {
    throw new Error(`Could not find text node containing "${textToSelect}"`);
  }
  const start = targetNode.nodeValue.indexOf(textToSelect);
  const range = document.createRange();
  range.setStart(targetNode, start);
  range.setEnd(targetNode, start + textToSelect.length);
  const sel = window.getSelection();
  sel?.removeAllRanges();
  sel?.addRange(range);
}

describe("Multi-user Visitor, Member, and Admin workflows", () => {
  beforeEach(() => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    mockNeonState.adapter.getSession.mockReset();
    mockNeonState.adapter.getSession.mockResolvedValue({ data: null });
    mockNeonState.adapter.signUp.email.mockClear();
    mockNeonState.adapter.signIn.email.mockClear();
    mockNeonState.adapter.signOut.mockClear();
    mockNeonState.adapter.deleteUser.mockClear();
    mockNeonState.getJWTToken.mockClear();
    resetAuthState();
    clearEditorialCaches();
    resetEditorialSession();
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState(null, "", "#");
  });

  it("supports Visitor local study state, annotations, notebook CRUD, client-side export, and hides Admin/Member actions", async () => {
    const shared = makeSharedArticle();
    const createObjectUrlSpy = vi.fn(() => "blob:visitor-export");
    const revokeObjectUrlSpy = vi.fn();
    const origCreateObjectUrl = URL.createObjectURL;
    const origRevokeObjectUrl = URL.revokeObjectURL;
    URL.createObjectURL = createObjectUrlSpy;
    URL.revokeObjectURL = revokeObjectUrlSpy;
    const anchorClickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});

    try {
      let currentProfile: UserProfile | null = null;
      vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
        const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
        if (url.includes("data/digest.json")) {
          return jsonResponse(makeDigest());
        }
        if (url.endsWith("/api/status") || url.includes("/api/status?")) {
          return jsonResponse({
            mode: "local",
            refreshing: false,
            stage: "idle",
            last_refresh_at: "2026-12-04T08:00:00Z",
            last_error: null,
            llm_enabled: false,
            sources: [],
          });
        }
      if (url.includes("/api/auth/config")) {
        return jsonResponse({ auth_mode: "neon", neon_auth_url: "https://auth.example.test" });
      }
      if (url.includes("/api/auth/me")) {
        return jsonResponse({ authenticated: Boolean(currentProfile), user: currentProfile });
      }
      if (url.includes("/api/editorials/meta")) {
        return jsonResponse(makeMeta({ total_articles_count: 1, llm_grading_available: false }));
      }
      if (url.includes("/api/editorials/shared_1")) {
        return jsonResponse(shared);
      }
      if (url.includes("/api/editorials")) {
        return jsonResponse({ articles: [toSummary(shared)], total: 1 });
      }
      return jsonResponse({}, 404);
    });

    render(App);

    // Header shows Sign In / Sign Up and hides Portal Health pill and Refresh Now
    await screen.findByRole("button", { name: "Sign In" });
    expect(screen.getByRole("button", { name: "Sign Up" })).toBeTruthy();
    expect(document.querySelector(".health-pill")).toBeNull();
    expect(screen.queryByRole("button", { name: /Refresh Now/i })).toBeNull();

    // Switch to Editorials workspace
    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await screen.findByText("Climate Adaptation Finance");

    // Admin/Member mutations are hidden for Visitors
    expect(screen.queryByRole("button", { name: "+ Paste / Import" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Refresh Editorials/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /Deep Grade with AI/i })).toBeNull();
    expect(document.querySelector(".source-health-box")).toBeNull();

    // Open reader and verify edit/theme/delete buttons are hidden
    await fireEvent.click(screen.getByText("Climate Adaptation Finance"));
    await screen.findByText(/predictable adaptation grants/i);
    expect(screen.queryByRole("button", { name: "Edit Markdown" })).toBeNull();
    expect(screen.queryByRole("button", { name: /BCS Themes/i })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();

    // Toggle Read & Read Later -> persisted in localStorage
    await fireEvent.click(screen.getAllByRole("button", { name: "Mark Read" })[0]);
    await screen.findAllByRole("button", { name: "✓ Read (Mark Unread)" });
    await fireEvent.click(screen.getAllByRole("button", { name: "☆ Read Later" })[0]);
    await screen.findByRole("button", { name: "★ Saved for Later" });

    const studyMap = getVisitorStudyStateMap();
    expect(studyMap.shared_1?.is_read).toBe(true);
    expect(studyMap.shared_1?.is_bookmarked).toBe(true);
    expect(localStorage.getItem(VISITOR_STUDY_STATE_KEY)).toContain("shared_1");

    // Highlight & annotate in EditorialReader -> persisted in localStorage
    const para0 = document.querySelector('p[data-paragraph-index="0"]');
    expect(para0).toBeTruthy();
    selectTextInParagraph(para0!, "adaptation grants");
    await fireEvent.mouseUp(para0!);
    const popover = await screen.findByLabelText("Create editorial annotation");
    await fireEvent.click(within(popover).getByRole("button", { name: "Save Highlight" }));
    await waitFor(() => {
      const mark = document.querySelector('p[data-paragraph-index="0"] mark');
      expect(mark?.textContent).toBe("adaptation grants");
    });
    expect(getVisitorAnnotations()).toHaveLength(1);
    expect(localStorage.getItem(VISITOR_ANNOTATIONS_KEY)).toContain("adaptation grants");

    // Back to feed -> verify Visitor sync banner + Read/Unread/Bookmarked filters
    await fireEvent.click(screen.getAllByRole("button", { name: "← Back to Editorials" })[0]);
    await screen.findByLabelText("Local browser notes notice");
    await fireEvent.click(screen.getByRole("button", { name: "Unread" }));
    await screen.findByText("No editorials match the current filters.");
    await fireEvent.click(screen.getByRole("button", { name: "Read Later" }));
    await screen.findByText("Climate Adaptation Finance");

    // Clicking "Sign Up to Sync" opens AuthModal in signup mode
    await fireEvent.click(screen.getByRole("button", { name: "Sign Up to Sync" }));
    const authDialog = await screen.findByRole("dialog", { name: "Create Account" });
    expect(authDialog).toBeTruthy();
    await fireEvent.click(within(authDialog).getByRole("button", { name: "Close" }));

    // Switch to Essay Notebook -> view, edit, export client-side Markdown, then delete
    await fireEvent.click(screen.getByRole("tab", { name: "Essay Notebook" }));
    await screen.findByText("adaptation grants");
    expect(screen.getByLabelText("Sync local notes")).toBeTruthy();

    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const editArea = document.querySelector("textarea.edit-textarea") as HTMLTextAreaElement;
    await fireEvent.input(editArea, { target: { value: "Updated visitor note body" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Updated visitor note body");

    // Unit + button check for client-side Markdown export
    const mdText = renderNotebookMarkdownClient(getVisitorAnnotations(), makeMeta().themes);
    expect(mdText).toContain("adaptation grants");
    expect(mdText).toContain("Updated visitor note body");

    await fireEvent.click(screen.getByRole("button", { name: "Export Markdown (.md)" }));
    await waitFor(() => {
      expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
      expect(anchorClickSpy).toHaveBeenCalledTimes(1);
    });

    await fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => {
      expect(getVisitorAnnotations()).toHaveLength(0);
    });
    } finally {
      URL.createObjectURL = origCreateObjectUrl;
      URL.revokeObjectURL = origRevokeObjectUrl;
    }
  });

  it("auto-merges Visitor local data on sign-up (200 OK clears storage) and preserves + retries when sync fails (500)", async () => {
    const shared = makeSharedArticle();
    setVisitorStudyState("shared_1", { is_read: true, is_bookmarked: true });
    createVisitorAnnotation(
      {
        article_id: "shared_1",
        paragraph_index: 0,
        start_offset: 0,
        end_offset: 10,
        quote_text: "Bangladesh",
        note_type: "data_stat",
        theme_id: "economy_ldc",
        note_body: "Key stat",
      },
      {
        title: shared.title,
        source_name: shared.source_name,
        scope: shared.scope,
        published_at: shared.published_at,
        url: shared.url,
      }
    );

    const memberUser = makeUser();
    let syncShouldFail = true;
    const syncPayloads: unknown[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("data/digest.json")) return jsonResponse(makeDigest());
      if (url.endsWith("/api/status")) {
        return jsonResponse({
          mode: "local",
          refreshing: false,
          stage: "idle",
          last_refresh_at: null,
          last_error: null,
          llm_enabled: false,
          sources: [],
        });
      }
      if (url.includes("/api/auth/config")) {
        return jsonResponse({ auth_mode: "neon", neon_auth_url: "https://auth.example.test" });
      }
      if (url.includes("/api/auth/me")) {
        return jsonResponse({ authenticated: true, user: memberUser });
      }
      if (url.includes("/api/auth/sync-visitor") && init?.method === "POST") {
        syncPayloads.push(JSON.parse(String(init.body)));
        if (syncShouldFail) {
          return jsonResponse({ detail: "Temporary sync failure" }, 500);
        }
        return jsonResponse({
          synced_study_states: 1,
          synced_annotations: 1,
          skipped: 0,
        });
      }
      return jsonResponse({}, 404);
    });

    render(App);
    const signUpBtn = await screen.findByRole("button", { name: "Sign Up" });
    await fireEvent.click(signUpBtn);
    const modal = await screen.findByRole("dialog", { name: "Create Account" });

    await fireEvent.input(within(modal).getByLabelText("Display Name"), {
      target: { value: "Nadia Rahman" },
    });
    await fireEvent.input(within(modal).getByLabelText("Email"), {
      target: { value: "nadia@example.com" },
    });
    await fireEvent.input(within(modal).getByLabelText("Password"), {
      target: { value: "SuperSecret123!" },
    });
    await fireEvent.click(within(modal).getByRole("button", { name: "Create Account" }));

    // 500 failure preserves localStorage and displays retryable notice
    const banner = await screen.findByRole("status");
    expect(banner.textContent).toContain("still saved in this browser");
    expect(hasVisitorLocalData()).toBe(true);
    expect(syncPayloads).toHaveLength(1);

    // Retry Sync succeeds (200 OK) -> clears localStorage and announces synced count
    syncShouldFail = false;
    await fireEvent.click(within(banner).getByRole("button", { name: "Retry Sync" }));
    await waitFor(() => {
      expect(hasVisitorLocalData()).toBe(false);
    });
    await screen.findByText(/Synced 1 highlight and 1 saved editorial status from this browser/i);
  });

  it("renders synced highlights in EditorialReader immediately on sign-up and on Retry Sync without page reload", async () => {
    const shared = makeSharedArticle();
    const memberUser = makeUser();
    let serverAnnotations: EditorialAnnotation[] = [];
    let isServerAuthed = false;
    let syncShouldFail = false;
    const eventLog: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("data/digest.json")) return jsonResponse(makeDigest());
      if (url.endsWith("/api/status")) {
        return jsonResponse({
          mode: "local",
          refreshing: false,
          stage: "idle",
          last_refresh_at: null,
          last_error: null,
          llm_enabled: false,
          sources: [],
        });
      }
      if (url.includes("/api/auth/config")) {
        return jsonResponse({ auth_mode: "neon", neon_auth_url: "https://auth.example.test" });
      }
      if (url.includes("/api/auth/me")) {
        return jsonResponse({ authenticated: isServerAuthed, user: isServerAuthed ? memberUser : null });
      }
      if (url.includes("/api/auth/sync-visitor") && init?.method === "POST") {
        eventLog.push("sync-visitor");
        if (syncShouldFail) {
          return jsonResponse({ detail: "Temporary sync failure" }, 500);
        }
        const body = JSON.parse(String(init.body)) as {
          annotations: Array<{
            article_id: string;
            paragraph_index: number;
            start_offset: number;
            end_offset: number;
            quote_text: string;
            note_type: EditorialAnnotation["note_type"];
            theme_id: string | null;
            note_body: string;
          }>;
        };
        serverAnnotations = body.annotations.map((ann, idx) => ({
          id: `srv_ann_${idx + 1}`,
          article_id: ann.article_id,
          paragraph_index: ann.paragraph_index,
          start_offset: ann.start_offset,
          end_offset: ann.end_offset,
          quote_text: ann.quote_text,
          note_type: ann.note_type,
          theme_id: ann.theme_id,
          note_body: ann.note_body,
          created_at: "2026-12-06T12:00:00Z",
          updated_at: "2026-12-06T12:00:00Z",
        }));
        return jsonResponse({
          synced_study_states: 0,
          synced_annotations: serverAnnotations.length,
          skipped_annotations: 0,
        });
      }
      if (url.includes("/api/editorials/meta")) {
        return jsonResponse(makeMeta({ total_articles_count: 1 }));
      }
      if (url.includes("/api/editorials/shared_1")) {
        eventLog.push(isServerAuthed ? "get-article:authed" : "get-article:visitor");
        return jsonResponse({
          ...shared,
          annotations: isServerAuthed ? serverAnnotations : [],
          annotation_count: isServerAuthed ? serverAnnotations.length : 0,
        });
      }
      if (url.includes("/api/editorials")) {
        return jsonResponse({ articles: [toSummary(shared)], total: 1 });
      }
      return jsonResponse({}, 404);
    });

    // Scenario 1: Open EditorialReader as Visitor, create highlight, sign up -> synced mark appears immediately
    const { unmount } = render(App);
    await screen.findByRole("button", { name: "Sign Up" });
    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await fireEvent.click(await screen.findByText("Climate Adaptation Finance"));
    await screen.findByText(/predictable adaptation grants/i);

    const para0 = document.querySelector('p[data-paragraph-index="0"]');
    selectTextInParagraph(para0!, "adaptation grants");
    await fireEvent.mouseUp(para0!);
    const popover = await screen.findByLabelText("Create editorial annotation");
    await fireEvent.click(within(popover).getByRole("button", { name: "Save Highlight" }));
    await waitFor(() => {
      expect(document.querySelector('p[data-paragraph-index="0"] mark')?.textContent).toBe(
        "adaptation grants"
      );
    });

    isServerAuthed = true;
    await fireEvent.click(screen.getByRole("button", { name: "Sign Up" }));
    const modal = await screen.findByRole("dialog", { name: "Create Account" });
    await fireEvent.input(within(modal).getByLabelText("Display Name"), {
      target: { value: "Nadia Rahman" },
    });
    await fireEvent.input(within(modal).getByLabelText("Email"), {
      target: { value: "nadia@example.com" },
    });
    await fireEvent.input(within(modal).getByLabelText("Password"), {
      target: { value: "SuperSecret123!" },
    });
    await fireEvent.click(within(modal).getByRole("button", { name: "Create Account" }));

    await screen.findByText(/Synced 1 highlight from this browser/i);
    await waitFor(() => {
      expect(document.querySelector('p[data-paragraph-index="0"] mark')?.textContent).toBe(
        "adaptation grants"
      );
    });
    const syncIdx = eventLog.indexOf("sync-visitor");
    const authedGetIdx = eventLog.indexOf("get-article:authed");
    expect(syncIdx).toBeGreaterThan(-1);
    expect(authedGetIdx).toBeGreaterThan(syncIdx);

    // Scenario 2: Failed initial sync (500), then Retry Sync (200) -> highlight immediately appears
    unmount();
    resetAuthState();
    clearEditorialCaches();
    resetEditorialSession();
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState(null, "", "#");
    serverAnnotations = [];
    isServerAuthed = false;
    syncShouldFail = true;

    render(App);
    await screen.findByRole("button", { name: "Sign Up" });
    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await fireEvent.click(await screen.findByText("Climate Adaptation Finance"));
    await screen.findByText(/predictable adaptation grants/i);
    const para0Retry = document.querySelector('p[data-paragraph-index="0"]');
    selectTextInParagraph(para0Retry!, "adaptation grants");
    await fireEvent.mouseUp(para0Retry!);
    const popoverRetry = await screen.findByLabelText("Create editorial annotation");
    await fireEvent.click(within(popoverRetry).getByRole("button", { name: "Save Highlight" }));
    await waitFor(() => {
      expect(document.querySelector('p[data-paragraph-index="0"] mark')?.textContent).toBe(
        "adaptation grants"
      );
    });

    isServerAuthed = true;
    await fireEvent.click(screen.getByRole("button", { name: "Sign Up" }));
    const modalRetry = await screen.findByRole("dialog", { name: "Create Account" });
    await fireEvent.input(within(modalRetry).getByLabelText("Display Name"), {
      target: { value: "Nadia Rahman" },
    });
    await fireEvent.input(within(modalRetry).getByLabelText("Email"), {
      target: { value: "nadia@example.com" },
    });
    await fireEvent.input(within(modalRetry).getByLabelText("Password"), {
      target: { value: "SuperSecret123!" },
    });
    await fireEvent.click(within(modalRetry).getByRole("button", { name: "Create Account" }));

    const retryBanner = await screen.findByRole("status");
    expect(retryBanner.textContent).toContain("still saved in this browser");
    expect(document.querySelector('p[data-paragraph-index="0"] mark')).toBeNull();

    syncShouldFail = false;
    await fireEvent.click(within(retryBanner).getByRole("button", { name: "Retry Sync" }));
    await screen.findByText(/Synced 1 highlight from this browser/i);
    await waitFor(() => {
      expect(document.querySelector('p[data-paragraph-index="0"] mark')?.textContent).toBe(
        "adaptation grants"
      );
    });
  });

  it("enforces Member capabilities: Personal Editorials, Profile edits & account deletion, no Shared edit or Admin controls", async () => {
    let memberUser = makeUser();
    const shared = makeSharedArticle();
    const personal = makePersonalArticle(memberUser.user_id);

    mockNeonState.adapter.getSession.mockResolvedValue({
      data: { session: { id: "sess_1" }, user: { id: memberUser.user_id } },
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("data/digest.json")) return jsonResponse(makeDigest());
      if (url.endsWith("/api/status")) {
        return jsonResponse({
          mode: "local",
          refreshing: false,
          stage: "idle",
          last_refresh_at: null,
          last_error: null,
          llm_enabled: false,
          sources: [],
        });
      }
      if (url.includes("/api/auth/config")) {
        return jsonResponse({ auth_mode: "neon", neon_auth_url: "https://auth.example.test" });
      }
      if (url.includes("/api/auth/me")) {
        return jsonResponse({ authenticated: true, user: memberUser });
      }
      if (url.includes("/api/auth/profile") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body)) as {
          display_name?: string;
          bio?: string;
          study_focus?: string;
        };
        memberUser = makeUser({
          display_name: body.display_name ?? memberUser.display_name,
          bio: body.bio ?? memberUser.bio,
          study_focus: body.study_focus ?? memberUser.study_focus,
        });
        return jsonResponse(memberUser);
      }
      if (url.includes("/api/auth/account") && init?.method === "DELETE") {
        return jsonResponse({ deleted: true });
      }
      if (url.includes("/api/editorials/meta")) {
        return jsonResponse(makeMeta());
      }
      if (url.includes("/api/editorials/shared_1")) {
        return jsonResponse(shared);
      }
      if (url.includes("/api/editorials/pers_1")) {
        return jsonResponse(personal);
      }
      if (url.includes("/api/editorials")) {
        return jsonResponse({
          articles: [toSummary(personal), toSummary(shared)],
          total: 2,
        });
      }
      return jsonResponse({}, 404);
    });

    render(App);
    const userMenuBtn = await screen.findByRole("button", { name: /Nadia Rahman/i });
    expect(document.querySelector(".health-pill")).toBeNull();
    expect(screen.queryByRole("button", { name: /Refresh Now/i })).toBeNull();

    // Switch to Editorials
    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await screen.findByText("My Personal BCS Draft Essay");
    expect(screen.getByText("Personal")).toBeTruthy();

    // Admin controls hidden
    expect(screen.queryByRole("button", { name: /Refresh Editorials/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /Deep Grade with AI/i })).toBeNull();
    expect(document.querySelector(".source-health-box")).toBeNull();

    // "+ Paste / Import" shows Personal-only hint (no Visibility dropdown)
    await fireEvent.click(screen.getByRole("button", { name: "+ Paste / Import" }));
    const importDialog = await screen.findByRole("dialog", { name: "Add Editorial to Reading Desk" });
    expect(within(importDialog).queryByLabelText("Visibility")).toBeNull();
    expect(within(importDialog).getByText(/Saved to your/i)).toBeTruthy();
    await fireEvent.click(within(importDialog).getByRole("button", { name: "Cancel" }));

    // Own Personal Editorial CAN be edited/deleted
    await fireEvent.click(screen.getByText("My Personal BCS Draft Essay"));
    await screen.findByRole("button", { name: "Edit Markdown" });
    expect(screen.getByRole("button", { name: /BCS Themes/i })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy();

    // Shared Editorial CANNOT be edited/deleted by Member
    await fireEvent.click(screen.getAllByRole("button", { name: "← Back to Editorials" })[0]);
    await fireEvent.click(screen.getByText("Climate Adaptation Finance"));
    await screen.findByText(/predictable adaptation grants/i);
    expect(screen.queryByRole("button", { name: "Edit Markdown" })).toBeNull();
    expect(screen.queryByRole("button", { name: /BCS Themes/i })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();

    // User menu has Profile, NO Manage Users -> open ProfileModal and save profile
    await fireEvent.click(userMenuBtn);
    expect(screen.queryByRole("menuitem", { name: "Manage Users" })).toBeNull();
    await fireEvent.click(screen.getByRole("menuitem", { name: "Profile" }));

    const profileDialog = await screen.findByRole("dialog", { name: "Profile" });
    await fireEvent.input(within(profileDialog).getByLabelText("Display Name"), {
      target: { value: "Nadia B." },
    });
    await fireEvent.input(within(profileDialog).getByLabelText("Target Exam / Study Focus (optional)"), {
      target: { value: "48th BCS Viva" },
    });
    await fireEvent.click(within(profileDialog).getByRole("button", { name: "Save Profile" }));
    await within(profileDialog).findByText("Profile saved.");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Nadia B\./i })).toBeTruthy();
    });

    // Account deletion returns user to Visitor state
    await fireEvent.click(within(profileDialog).getByRole("button", { name: "Delete My Account" }));
    await fireEvent.click(
      within(profileDialog).getByRole("button", { name: "Confirm Permanent Delete" })
    );
    await screen.findByRole("button", { name: "Sign In" });
  });

  it("grants Admin full controls: Portal Health, Refresh, Shared editorial edit/delete, Visibility toggle, and Manage Users", async () => {
    const adminUser = makeUser({
      user_id: "u_admin_1",
      email: "boss@example.com",
      display_name: "Chief Admin",
      role: "admin",
    });
    const shared = makeSharedArticle();
    let adminUsers: AdminUserSummary[] = [
      { ...adminUser, annotations_count: 3, personal_editorials_count: 0 },
      {
        ...makeUser({ user_id: "u_member_2", email: "reader@example.com", display_name: "Reader Two" }),
        annotations_count: 1,
        personal_editorials_count: 1,
      },
    ];

    mockNeonState.adapter.getSession.mockResolvedValue({
      data: { session: { id: "sess_adm" }, user: { id: adminUser.user_id } },
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("data/digest.json")) return jsonResponse(makeDigest());
      if (url.endsWith("/api/status")) {
        return jsonResponse({
          mode: "local",
          refreshing: false,
          stage: "idle",
          last_refresh_at: "2026-12-04T08:00:00Z",
          last_error: null,
          llm_enabled: true,
          sources: [],
        });
      }
      if (url.includes("/api/auth/config")) {
        return jsonResponse({ auth_mode: "neon", neon_auth_url: "https://auth.example.test" });
      }
      if (url.includes("/api/auth/me")) {
        return jsonResponse({ authenticated: true, user: adminUser });
      }
      if (url.includes("/api/admin/users/u_member_2") && init?.method === "PATCH") {
        const body = JSON.parse(String(init.body)) as { role?: "admin" | "member" };
        adminUsers = adminUsers.map((u) =>
          u.user_id === "u_member_2" ? { ...u, role: body.role ?? u.role } : u
        );
        return jsonResponse(adminUsers.find((u) => u.user_id === "u_member_2"));
      }
      if (url.includes("/api/admin/users/u_member_2") && init?.method === "DELETE") {
        adminUsers = adminUsers.filter((u) => u.user_id !== "u_member_2");
        return jsonResponse({ deleted: true });
      }
      if (url.includes("/api/admin/users")) {
        return jsonResponse(adminUsers);
      }
      if (url.includes("/api/editorials/meta")) {
        return jsonResponse(makeMeta());
      }
      if (url.includes("/api/editorials/shared_1")) {
        return jsonResponse(shared);
      }
      if (url.includes("/api/editorials")) {
        return jsonResponse({ articles: [toSummary(shared)], total: 1 });
      }
      return jsonResponse({}, 404);
    });

    render(App);
    const userMenuBtn = await screen.findByRole("button", { name: /Chief Admin/i });
    expect(document.querySelector(".health-pill")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Refresh Now/i })).toBeTruthy();

    // Switch to Editorials -> Admin operational buttons + Shared/Personal visibility toggle
    await fireEvent.click(screen.getByRole("tab", { name: "Editorials" }));
    await screen.findByRole("button", { name: "Refresh Editorials" });
    expect(screen.getByRole("button", { name: /Deep Grade with AI/i })).toBeTruthy();
    expect(document.querySelector(".source-health-box")).toBeTruthy();

    await fireEvent.click(screen.getByRole("button", { name: "+ Paste / Import" }));
    const importDialog = await screen.findByRole("dialog", { name: "Add Editorial to Reading Desk" });
    const visSelect = within(importDialog).getByLabelText("Visibility") as HTMLSelectElement;
    expect(visSelect.value).toBe("shared");
    await fireEvent.click(within(importDialog).getByRole("button", { name: "Cancel" }));

    // Admin can edit & delete Shared Editorial
    await fireEvent.click(screen.getByText("Climate Adaptation Finance"));
    await screen.findByRole("button", { name: "Edit Markdown" });
    expect(screen.getByRole("button", { name: /BCS Themes/i })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy();

    // Manage Users modal: list, promote, delete
    await fireEvent.click(userMenuBtn);
    await fireEvent.click(screen.getByRole("menuitem", { name: "Manage Users" }));
    const usersDialog = await screen.findByRole("dialog", { name: "Manage Users" });
    await within(usersDialog).findByText("Reader Two");

    const makeAdminBtn = within(usersDialog).getByRole("button", { name: "Make Admin" });
    await fireEvent.click(makeAdminBtn);
    await within(usersDialog).findByRole("button", { name: "Demote" });

    // Only non-self row has Delete button
    const deleteButtons = within(usersDialog).getAllByRole("button", { name: "Delete" });
    expect(deleteButtons).toHaveLength(1);
    await fireEvent.click(deleteButtons[0]);
    await fireEvent.click(within(usersDialog).getByRole("button", { name: "Confirm Delete" }));
    await waitFor(() => {
      expect(within(usersDialog).queryByText("Reader Two")).toBeNull();
    });
  });
});
