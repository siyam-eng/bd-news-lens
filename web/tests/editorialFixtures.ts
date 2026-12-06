import { vi } from "vitest";
import type {
  EditorialArticleDetail,
  EditorialsMeta,
} from "../src/lib/editorialTypes";
import type { DigestV1 } from "../src/lib/types";

export function makeDigest(): DigestV1 {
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

export function makeMeta(): EditorialsMeta {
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

export function makeArticle(overrides: Partial<EditorialArticleDetail> = {}): EditorialArticleDetail {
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

export function makeArticles(): EditorialArticleDetail[] {
  return [makeArticle()];
}

export function stubShellFetch(options: { localMode?: boolean } = {}) {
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
