<script lang="ts">
  import { onMount } from "svelte";
  import type { PerspectiveMeta, SourceHealthItem, UILang } from "../lib/types";

  interface Props {
    open: boolean;
    sourceHealth: SourceHealthItem[];
    perspectivesMeta: Record<string, PerspectiveMeta>;
    lang: UILang;
    onClose: () => void;
  }

  let { open, sourceHealth, perspectivesMeta, lang, onClose }: Props = $props();
  let dialogEl: HTMLDialogElement | undefined = $state();

  $effect(() => {
    if (!dialogEl) return;
    if (open && !dialogEl.open) {
      if (typeof dialogEl.showModal === "function") {
        dialogEl.showModal();
      } else {
        dialogEl.setAttribute("open", "");
      }
    } else if (!open && dialogEl.open) {
      if (typeof dialogEl.close === "function") {
        dialogEl.close();
      } else {
        dialogEl.removeAttribute("open");
      }
    }
  });

  onMount(() => {
    const el = dialogEl;
    if (!el || "closedBy" in HTMLDialogElement.prototype) return;

    const outside = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      return (
        e.clientX < r.left ||
        e.clientX > r.right ||
        e.clientY < r.top ||
        e.clientY > r.bottom
      );
    };

    let pressedOutside = false;
    const onDown = (e: PointerEvent) => {
      pressedOutside = outside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && outside(e)) {
        el.close?.();
      }
    };

    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointerup", onUp);
    return () => {
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointerup", onUp);
    };
  });
</script>

<dialog
  bind:this={dialogEl}
  closedby="any"
  aria-labelledby="health-modal-title"
  onclose={onClose}
>
  <div class="modal-head">
    <h1 id="health-modal-title" lang={lang}>
      {lang === "bn" ? "পোর্টাল সিঙ্ক অবস্থা" : "Portal Sync Diagnostics"}
    </h1>
    <form method="dialog">
      <button type="submit" class="close-btn">
        {lang === "bn" ? "বন্ধ করুন" : "Close"}
      </button>
    </form>
  </div>

  <div class="modal-body">
    <table>
      <thead>
        <tr>
          <th>{lang === "bn" ? "পোর্টাল" : "Portal"}</th>
          <th>{lang === "bn" ? "ভাষা" : "Lang"}</th>
          <th>{lang === "bn" ? "দৃষ্টিভঙ্গি" : "Perspective"}</th>
          <th>{lang === "bn" ? "অবস্থা" : "Status"}</th>
          <th>{lang === "bn" ? "সংবাদ" : "Found"}</th>
          <th>{lang === "bn" ? "সময়" : "Latency"}</th>
        </tr>
      </thead>
      <tbody>
        {#each sourceHealth as row (row.source_id)}
          {@const meta = perspectivesMeta[row.perspective]}
          <tr>
            <td>
              <div class="portal-name" lang={lang}>
                {lang === "bn" ? row.name_bn : row.name}
              </div>
              {#if row.error_message}
                <div class="err-msg">{row.error_message}</div>
              {/if}
            </td>
            <td>{row.language.toUpperCase()}</td>
            <td lang={lang}>{lang === "bn" ? (meta?.label_bn ?? row.perspective) : (meta?.label_en ?? row.perspective)}</td>
            <td>
              <span class="status-tag status-{row.status}">{row.status}</span>
            </td>
            <td>{row.articles_found}</td>
            <td>{row.latency_ms} ms</td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
</dialog>

<style>
  .modal-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 16px 20px;
    border-bottom: 1px solid var(--border);
  }

  .modal-head h1 {
    margin: 0;
    font-size: 1.15rem;
    font-family: var(--font-serif);
  }

  .close-btn {
    padding: 5px 12px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface-muted);
    cursor: pointer;
    font-size: 0.85rem;
  }

  .modal-body {
    padding: 14px 20px 20px;
    overflow: auto;
  }

  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.85rem;
  }

  th,
  td {
    text-align: left;
    padding: 8px 10px;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
  }

  th {
    color: var(--muted);
    font-weight: 600;
  }

  .portal-name {
    font-weight: 600;
  }

  .err-msg {
    margin-top: 2px;
    font-size: 0.78rem;
    color: var(--crimson);
  }

  .status-tag {
    display: inline-block;
    padding: 2px 7px;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
    background: var(--surface-muted);
  }

  .status-ok {
    background: var(--brand-soft);
    color: var(--brand);
  }

  .status-partial {
    background: var(--amber-soft);
    color: var(--amber);
  }

  .status-timeout,
  .status-blocked,
  .status-parse_error {
    background: var(--crimson-soft);
    color: var(--crimson);
  }
</style>
