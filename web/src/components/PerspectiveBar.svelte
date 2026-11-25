<script lang="ts">
  import type { PerspectiveMeta, StoryCoverage, UILang } from "../lib/types";

  interface Props {
    coverage: StoryCoverage;
    perspectivesMeta: Record<string, PerspectiveMeta>;
    lang: UILang;
  }

  let { coverage, perspectivesMeta, lang }: Props = $props();

  let segments = $derived.by(() => {
    const entries = Object.entries(coverage.by_perspective);
    const total = entries.reduce((sum, [, count]) => sum + count, 0) || 1;
    return entries.map(([key, count]) => {
      const meta = perspectivesMeta[key];
      return {
        key,
        count,
        pct: Math.round((count / total) * 1000) / 10,
        color: meta?.color ?? "#64748b",
        label: lang === "bn" ? (meta?.label_bn ?? key) : (meta?.label_en ?? key),
      };
    });
  });

  let perspectiveCount = $derived(Object.keys(coverage.by_perspective).length);
</script>

<div class="persp-wrap">
  <div
    class="bar-track"
    role="img"
    aria-label={segments.map((s) => `${s.label}: ${s.count}`).join(", ")}
  >
    {#each segments as seg (seg.key)}
      <span
        class="bar-seg"
        style:width="{seg.pct}%"
        style:background-color={seg.color}
        title="{seg.label}: {seg.count}"
      ></span>
    {/each}
  </div>

  <div class="coverage-summary" lang={lang}>
    <span>
      {lang === "bn"
        ? `${coverage.bangla_count} বাংলা · ${coverage.english_count} ইংরেজি · ${perspectiveCount} দৃষ্টিভঙ্গি`
        : `${coverage.bangla_count} Bangla · ${coverage.english_count} English · ${perspectiveCount} perspective${perspectiveCount === 1 ? "" : "s"}`}
    </span>
    <span class="legend">
      {#each segments as seg (seg.key)}
        <span class="legend-item">
          <span class="swatch" style:background-color={seg.color} aria-hidden="true"></span>
          <span>{seg.label} ({seg.count})</span>
        </span>
      {/each}
    </span>
  </div>
</div>

<style>
  .persp-wrap {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .bar-track {
    display: flex;
    height: 7px;
    width: 100%;
    border-radius: 999px;
    overflow: hidden;
    background: var(--surface-muted);
    gap: 1px;
  }

  .bar-seg {
    display: block;
    height: 100%;
    min-width: 6px;
  }

  .coverage-summary {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    font-size: 0.82rem;
    color: var(--muted);
  }

  .legend {
    display: inline-flex;
    flex-wrap: wrap;
    gap: 10px;
  }

  .legend-item {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }

  .swatch {
    width: 8px;
    height: 8px;
    border-radius: 2px;
    flex-shrink: 0;
  }
</style>
