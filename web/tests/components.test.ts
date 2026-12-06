import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../src/App.svelte";
import { resetAuthState } from "../src/lib/auth";
import type { DigestV1 } from "../src/lib/types";

function sampleDigest(llmMode: DigestV1["llm_mode"] = "full"): DigestV1 {
  return {
    schema_version: 1,
    generated_at: "2026-11-25T08:45:00Z",
    generated_at_bst: "2026-11-25 14:45 BDT",
    llm_mode: llmMode,
    models_used: {
      embedding: llmMode === "no_llm" ? null : "gemini-embedding-2",
      analysis: llmMode === "no_llm" ? null : "gemini-4-neon",
    },
    stats: {
      sources_total: 2,
      sources_synced: 2,
      articles_in_window: 10,
      stories_total: 1,
      stories_analyzed: llmMode === "no_llm" ? 0 : 1,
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
        articles_found: 5,
        new_articles: 2,
        latency_ms: 210,
        error_message: null,
      },
    ],
    stories: [
      {
        cluster_id: "c_1",
        rank: 1,
        importance_score: 88.2,
        score_breakdown: {
          breadth: 30,
          diversity: 18,
          prominence: 18,
          recency: 14,
          impact: 8.2,
        },
        topic: "Economy",
        is_blindspot: false,
        blindspot_type: null,
        blindspot_label_en: null,
        blindspot_label_bn: null,
        headline_en: "Central bank tightens policy rate",
        headline_bn: "নীতি সুদহার বাড়াল বাংলাদেশ ব্যাংক",
        summary_en: llmMode === "no_llm" ? null : "Bangladesh Bank raised policy rate by 50 bps.",
        summary_bn: llmMode === "no_llm" ? null : "বাংলাদেশ ব্যাংক নীতি সুদহার ৫০ বেসিস পয়েন্ট বাড়িয়েছে।",
        framing_en: llmMode === "no_llm" ? [] : ["Prothom Alo highlights consumer inflation."],
        framing_bn: llmMode === "no_llm" ? [] : ["প্রথম আলো ভোক্তা মূল্যস্ফীতিতে গুরুত্ব দিয়েছে।"],
        latest_published_at: "2026-11-25T08:15:00Z",
        coverage: {
          article_count: 2,
          unique_orgs: 2,
          bangla_count: 1,
          english_count: 1,
          by_perspective: { mainstream_liberal: 2 },
        },
        articles: [
          {
            id: "a1",
            source_id: "prothom_alo",
            source_name: "Prothom Alo",
            source_name_bn: "প্রথম আলো",
            language: "bn",
            perspective: "mainstream_liberal",
            title: "মূল্যস্ফীতি কমাতে নীতি সুদহার বৃদ্ধি",
            snippet: "...",
            url: "https://www.prothomalo.com/business/1",
            published_at: "2026-11-25T08:10:00Z",
            homepage_rank: 1,
          },
        ],
      },
    ],
  };
}

describe("App dual-mode, language toggle, and no_llm degradation", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetAuthState();
    localStorage.clear();
  });

  it("hides Refresh Now in static mode (404 /api/status) and toggles EN <-> বাংলা", async () => {
    const digest = sampleDigest("full");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("digest.json")) {
          return new Response(JSON.stringify(digest), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("Not Found", { status: 404 });
      })
    );

    render(App);

    await waitFor(() => {
      expect(screen.getByText("Central bank tightens policy rate")).toBeTruthy();
    });

    expect(screen.queryByRole("button", { name: /Refresh Now/i })).toBeNull();

    const langBtn = screen.getByRole("button", { name: /Switch interface to Bangla/i });
    await fireEvent.click(langBtn);

    expect(screen.getByText("নীতি সুদহার বাড়াল বাংলাদেশ ব্যাংক")).toBeTruthy();
    expect(screen.getByText("প্রথম আলো ভোক্তা মূল্যস্ফীতিতে গুরুত্ব দিয়েছে।")).toBeTruthy();
  });

  it("shows Refresh Now in local mode and omits framing boxes cleanly in no_llm mode", async () => {
    const digest = sampleDigest("no_llm");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("digest.json")) {
          return new Response(JSON.stringify(digest), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.includes("api/status")) {
          return new Response(
            JSON.stringify({
              mode: "local",
              refreshing: false,
              stage: "idle",
              stage_detail: null,
              last_run_at: "2026-11-25T14:45:00+06:00",
              last_error: null,
              llm_enabled: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response("Not Found", { status: 404 });
      })
    );

    render(App);

    await waitFor(() => {
      expect(screen.getByText("Central bank tightens policy rate")).toBeTruthy();
    });

    expect(screen.getByRole("button", { name: /Refresh Now/i })).toBeTruthy();
    expect(screen.queryByText(/How outlets frame this story/i)).toBeNull();
    expect(screen.getByText(/Non-LLM mode/i)).toBeTruthy();
  });

  it("opens HealthModal and updates meta color-scheme when toggling theme", async () => {
    const digest = sampleDigest("full");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("digest.json")) {
          return new Response(JSON.stringify(digest), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("Not Found", { status: 404 });
      })
    );

    render(App);

    await waitFor(() => {
      expect(screen.getByText("Central bank tightens policy rate")).toBeTruthy();
    });

    const healthBtn = screen.getByRole("button", { name: /2\/2 portals synced/i });
    await fireEvent.click(healthBtn);
    expect(screen.getByText("Portal Sync Diagnostics")).toBeTruthy();
    expect(screen.getByText("210 ms")).toBeTruthy();
    expect(screen.getAllByText("Prothom Alo").length).toBeGreaterThanOrEqual(2);

    const dialog = document.querySelector("dialog");
    expect(dialog?.hasAttribute("open")).toBe(true);
    dialog?.close();
    expect(dialog?.hasAttribute("open")).toBe(false);

    const meta = document.querySelector('meta[name="color-scheme"]');
    expect(meta?.getAttribute("content")).toBe("light dark");

    const themeBtn = screen.getByRole("button", { name: /Switch to dark theme/i });
    await fireEvent.click(themeBtn);
    expect(meta?.getAttribute("content")).toBe("dark");
    expect(localStorage.getItem("color-scheme")).toBe("dark");

    const themeBtnBack = screen.getByRole("button", { name: /Switch to light theme/i });
    await fireEvent.click(themeBtnBack);
    expect(meta?.getAttribute("content")).toBe("light dark");
    expect(localStorage.getItem("color-scheme")).toBeNull();
  });

  it("renders the BrandLogo SVG in the masthead across EN <-> বাংলা switches", async () => {
    const digest = sampleDigest("full");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("digest.json")) {
          return new Response(JSON.stringify(digest), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("Not Found", { status: 404 });
      })
    );

    const { container } = render(App);

    await waitFor(() => {
      expect(screen.getByText("Central bank tightens policy rate")).toBeTruthy();
    });

    const brandBlock = container.querySelector(".brand-block");
    expect(brandBlock).toBeTruthy();
    const logoSvg = brandBlock?.querySelector("svg.brand-logo");
    expect(logoSvg).toBeTruthy();
    expect(logoSvg?.getAttribute("viewBox")).toBe("0 0 64 64");
    expect(brandBlock?.textContent).toContain("BD News Lens");

    const langBtn = screen.getByRole("button", { name: /Switch interface to Bangla/i });
    await fireEvent.click(langBtn);

    expect(brandBlock?.querySelector("svg.brand-logo")).toBeTruthy();
    expect(brandBlock?.textContent).toContain("বিডি নিউজ লেন্স");
  });
});
