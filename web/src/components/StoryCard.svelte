<script lang="ts">
  import {
    formatRelativeTime,
    resolveDisplayFraming,
    resolveDisplayHeadline,
    resolveDisplaySummary,
    topicLabel,
  } from "../lib/filters";
  import type { PerspectiveMeta, StoryItem, UILang } from "../lib/types";
  import PerspectiveBar from "./PerspectiveBar.svelte";
  import SourcesDrawer from "./SourcesDrawer.svelte";

  interface Props {
    story: StoryItem;
    perspectivesMeta: Record<string, PerspectiveMeta>;
    lang: UILang;
    variant?: "hero" | "stream";
  }

  let { story, perspectivesMeta, lang, variant = "stream" }: Props = $props();

  let headline = $derived(resolveDisplayHeadline(story, lang));
  let summary = $derived(resolveDisplaySummary(story, lang));
  let framing = $derived(resolveDisplayFraming(story, lang));
  let blindspotLabel = $derived(
    lang === "bn" ? story.blindspot_label_bn : story.blindspot_label_en
  );
</script>

<article class="story-card" class:is-hero={variant === "hero"}>
  <div class="card-meta">
    <span class="rank-mark">#{story.rank}</span>
    <span class="topic-tag" lang={lang}>{topicLabel(story.topic, lang)}</span>

    {#if story.is_blindspot && blindspotLabel}
      <span class="blindspot-tag" lang={lang}>{blindspotLabel}</span>
    {/if}

    <span class="time-muted">{formatRelativeTime(story.latest_published_at, lang)}</span>

    <details class="score-disclosure">
      <summary class="score-pill" title={lang === "bn" ? "গুরুত্ব স্কোর বিবরণ" : "Score breakdown"}>
        {Math.round(story.importance_score)} / 100
      </summary>
      <div class="score-grid" lang={lang}>
        <div>
          <span>{lang === "bn" ? "মাধ্যম বিস্তৃতি" : "Breadth"}</span>
          <strong>{story.score_breakdown.breadth.toFixed(1)} / 35</strong>
        </div>
        <div>
          <span>{lang === "bn" ? "দৃষ্টিভঙ্গি ও দ্বিভাষিকতা" : "Perspective & Bilingual"}</span>
          <strong>{story.score_breakdown.diversity.toFixed(1)} / 20</strong>
        </div>
        <div>
          <span>{lang === "bn" ? "প্রথম পাতার গুরুত্ব" : "Front Page"}</span>
          <strong>{story.score_breakdown.prominence.toFixed(1)} / 20</strong>
        </div>
        <div>
          <span>{lang === "bn" ? "সাম্প্রতিকতা ও গতি" : "Recency & Burst"}</span>
          <strong>{story.score_breakdown.recency.toFixed(1)} / 15</strong>
        </div>
        <div>
          <span>{lang === "bn" ? "জনগুরুত্ব" : "Impact"}</span>
          <strong>{story.score_breakdown.impact.toFixed(1)} / 10</strong>
        </div>
      </div>
    </details>
  </div>

  <h2 class="headline" lang={headline.lang}>
    {headline.text}
    {#if headline.fallbackTag}
      <span class="fallback-lang-tag">[{headline.fallbackTag}]</span>
    {/if}
  </h2>

  {#if summary.text}
    <p class="summary" lang={summary.lang}>{summary.text}</p>
  {/if}

  <PerspectiveBar coverage={story.coverage} {perspectivesMeta} {lang} />

  {#if framing.items.length > 0}
    <div class="framing-box" lang={framing.lang}>
      <div class="framing-title">
        {lang === "bn" ? "সংবাদমাধ্যমের দৃষ্টিভঙ্গির পার্থক্য" : "How outlets frame this story"}
      </div>
      <ul class="framing-list">
        {#each framing.items as bullet (bullet)}
          <li>{bullet}</li>
        {/each}
      </ul>
    </div>
  {/if}

  <SourcesDrawer articles={story.articles} {perspectivesMeta} {lang} />
</article>

<style>
  .story-card {
    padding: 18px 20px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  .story-card.is-hero {
    border-top: 3px solid var(--brand);
    padding: 22px 24px;
  }

  .card-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    font-size: 0.82rem;
  }

  .rank-mark {
    font-weight: 700;
    color: var(--muted);
  }

  .topic-tag {
    padding: 2px 8px;
    border-radius: 4px;
    background: var(--surface-muted);
    font-weight: 600;
  }

  .blindspot-tag {
    padding: 2px 8px;
    border-radius: 4px;
    background: var(--crimson-soft);
    color: var(--crimson);
    font-weight: 600;
  }

  .time-muted {
    color: var(--muted);
  }

  .score-disclosure {
    margin-inline-start: auto;
    position: relative;
  }

  .score-pill {
    padding: 2px 9px;
    border: 1px solid var(--border);
    border-radius: 999px;
    background: var(--brand-soft);
    color: var(--brand);
    font-weight: 700;
    font-size: 0.78rem;
  }

  .score-grid {
    margin-top: 8px;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 6px 14px;
    font-size: 0.78rem;
  }

  .score-grid > div {
    display: flex;
    justify-content: space-between;
    gap: 8px;
  }

  .headline {
    margin: 0;
    font-family: var(--font-serif);
    font-size: 1.28rem;
    font-weight: 600;
    line-height: 1.32;
    max-width: 72ch;
  }

  .is-hero .headline {
    font-size: clamp(1.45rem, 2.6vw, 1.85rem);
    font-weight: 700;
  }

  .fallback-lang-tag {
    margin-inline-start: 6px;
    font-family: var(--font-sans);
    font-size: 0.72rem;
    font-weight: 600;
    color: var(--muted);
    vertical-align: middle;
  }

  .summary {
    margin: 0;
    max-width: 70ch;
    color: var(--ink);
    font-size: 0.96rem;
  }

  .framing-box {
    padding: 12px 14px;
    border-inline-start: 3px solid var(--brand);
    background: var(--surface-muted);
    border-radius: 0 6px 6px 0;
  }

  .framing-title {
    font-weight: 700;
    font-size: 0.84rem;
    color: var(--brand);
    margin-bottom: 6px;
  }

  .framing-list {
    margin: 0;
    padding-inline-start: 18px;
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 0.88rem;
    max-width: 70ch;
  }
</style>
