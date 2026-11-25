import { describe, expect, it } from "vitest";
import {
  filterStories,
  resolveDisplayHeadline,
  topicLabel,
} from "../src/lib/filters";
import type { StoryItem } from "../src/lib/types";
import { safeUrl } from "../src/lib/url";

function makeStory(overrides: Partial<StoryItem> = {}): StoryItem {
  return {
    cluster_id: "c_1",
    rank: 1,
    importance_score: 85.0,
    score_breakdown: {
      breadth: 30,
      diversity: 16,
      prominence: 18,
      recency: 13,
      impact: 8,
    },
    topic: "Economy",
    is_blindspot: false,
    blindspot_type: null,
    blindspot_label_en: null,
    blindspot_label_bn: null,
    headline_en: "Central bank raises policy rate",
    headline_bn: "নীতি সুদহার বাড়াল কেন্দ্রীয় ব্যাংক",
    summary_en: "Bangladesh Bank raised its policy rate on Wednesday.",
    summary_bn: "বুধবার নীতি সুদহার বাড়িয়েছে বাংলাদেশ ব্যাংক।",
    framing_en: ["The Business Standard focused on SME costs."],
    framing_bn: ["দ্য বিজনেস স্ট্যান্ডার্ড ক্ষুদ্র উদ্যোক্তাদের ঋণ ব্যয় তুলে ধরেছে।"],
    latest_published_at: "2026-11-25T08:15:00Z",
    coverage: {
      article_count: 2,
      unique_orgs: 2,
      bangla_count: 1,
      english_count: 1,
      by_perspective: {
        mainstream_liberal: 1,
        business_economic: 1,
      },
    },
    articles: [
      {
        id: "a1",
        source_id: "prothom_alo",
        source_name: "Prothom Alo",
        source_name_bn: "প্রথম আলো",
        language: "bn",
        perspective: "mainstream_liberal",
        title: "মূল্যস্ফীতি নিয়ন্ত্রণে নীতি সুদহার বৃদ্ধি",
        snippet: "...",
        url: "https://www.prothomalo.com/business/1",
        published_at: "2026-11-25T08:10:00Z",
        homepage_rank: 1,
      },
      {
        id: "a2",
        source_id: "tbs_news",
        source_name: "The Business Standard",
        source_name_bn: "টিবিএস",
        language: "en",
        perspective: "business_economic",
        title: "SME borrowing set to rise after BB hike",
        snippet: "...",
        url: "https://www.tbsnews.net/economy/1",
        published_at: "2026-11-25T08:15:00Z",
        homepage_rank: 2,
      },
    ],
    ...overrides,
  };
}

describe("filters and URL safety", () => {
  it("filters by blindspot view, perspective, and bilingual article text", () => {
    const s1 = makeStory();
    const s2 = makeStory({
      cluster_id: "c_2",
      rank: 2,
      topic: "Sports",
      is_blindspot: true,
      blindspot_type: "bangla_only",
      blindspot_label_en: "Bangla Press Only",
      blindspot_label_bn: "শুধু বাংলা সংবাদমাধ্যম",
      headline_en: null,
      headline_bn: "সিলেটে টাইগারদের অনুশীলন শুরু",
      summary_en: null,
      summary_bn: null,
      framing_en: [],
      framing_bn: [],
      coverage: {
        article_count: 3,
        unique_orgs: 3,
        bangla_count: 3,
        english_count: 0,
        by_perspective: { corporate_mainstream: 3 },
      },
    });

    const blindspots = filterStories([s1, s2], {
      view: "blindspots",
      topic: "All",
      perspective: "all",
      query: "",
    });
    expect(blindspots.map((s) => s.cluster_id)).toEqual(["c_2"]);

    const byPersp = filterStories([s1, s2], {
      view: "top",
      topic: "All",
      perspective: "business_economic",
      query: "",
    });
    expect(byPersp.map((s) => s.cluster_id)).toEqual(["c_1"]);

    const byBanglaKeyword = filterStories([s1, s2], {
      view: "top",
      topic: "All",
      perspective: "all",
      query: "টাইগারদের",
    });
    expect(byBanglaKeyword.map((s) => s.cluster_id)).toEqual(["c_2"]);
  });

  it("falls back cleanly when a story has only one language headline", () => {
    const banglaOnly = makeStory({ headline_en: null, headline_bn: "ঢাকা মেট্রো সূচি" });
    const resolved = resolveDisplayHeadline(banglaOnly, "en");
    expect(resolved).toEqual({
      text: "ঢাকা মেট্রো সূচি",
      lang: "bn",
      fallbackTag: "BN",
    });
    expect(topicLabel("Economy", "bn")).toBe("অর্থনীতি");
  });

  it("rejects unsafe URL schemes", () => {
    expect(safeUrl("https://www.prothomalo.com/news")).toBe("https://www.prothomalo.com/news");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(safeUrl("data:text/html,xss")).toBeNull();
  });
});
