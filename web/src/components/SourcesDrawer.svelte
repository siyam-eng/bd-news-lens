<script lang="ts">
  import { formatRelativeTime } from "../lib/filters";
  import type { DigestArticleItem, PerspectiveMeta, UILang } from "../lib/types";
  import { safeUrl } from "../lib/url";

  interface Props {
    articles: DigestArticleItem[];
    perspectivesMeta: Record<string, PerspectiveMeta>;
    lang: UILang;
  }

  let { articles, perspectivesMeta, lang }: Props = $props();
</script>

<details class="sources-drawer">
  <summary class="drawer-summary" lang={lang}>
    {lang === "bn"
      ? `সব সংবাদ সূত্র ও মূল শিরোনাম (${articles.length})`
      : `All sources & native headlines (${articles.length})`}
  </summary>

  <ul class="source-list">
    {#each articles as art (art.id)}
      {@const href = safeUrl(art.url)}
      {@const perspMeta = perspectivesMeta[art.perspective]}
      <li class="source-item">
        <div class="source-meta">
          <span
            class="persp-dot"
            style:background-color={perspMeta?.color ?? "#64748b"}
            aria-hidden="true"
          ></span>
          <span class="outlet-name" lang={lang}>
            {lang === "bn" ? art.source_name_bn : art.source_name}
          </span>
          <span class="lang-tag">{art.language.toUpperCase()}</span>
          {#if art.homepage_rank !== null && art.homepage_rank <= 5}
            <span class="lead-pill">Front Page #{art.homepage_rank}</span>
          {/if}
          <span class="time-text">{formatRelativeTime(art.published_at, lang)}</span>
        </div>

        <div class="source-title" lang={art.language}>
          {#if href}
            <a {href} target="_blank" rel="noopener noreferrer">{art.title}</a>
          {:else}
            <span>{art.title}</span>
          {/if}
        </div>
      </li>
    {/each}
  </ul>
</details>

<style>
  .sources-drawer {
    margin-top: 8px;
    border-top: 1px solid var(--border);
    padding-top: 10px;
  }

  .drawer-summary {
    font-size: 0.86rem;
    font-weight: 600;
    color: var(--brand);
  }

  .source-list {
    list-style: none;
    margin: 10px 0 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .source-item {
    padding: 8px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
  }

  .source-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    font-size: 0.78rem;
    color: var(--muted);
    margin-bottom: 4px;
  }

  .persp-dot {
    width: 8px;
    height: 8px;
    border-radius: 999px;
  }

  .outlet-name {
    font-weight: 600;
    color: var(--ink);
  }

  .lang-tag {
    padding: 1px 5px;
    border-radius: 4px;
    background: var(--surface-muted);
    font-size: 0.72rem;
    font-weight: 600;
  }

  .lead-pill {
    padding: 1px 6px;
    border-radius: 4px;
    background: var(--brand-soft);
    color: var(--brand);
    font-weight: 600;
    font-size: 0.72rem;
  }

  .source-title a {
    text-decoration: none;
    font-weight: 500;
  }

  .source-title a:hover {
    text-decoration: underline;
    color: var(--brand);
  }
</style>
