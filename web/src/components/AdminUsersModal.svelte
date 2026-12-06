<script lang="ts">
  import { onMount } from "svelte";
  import { deleteAdminUser, listAdminUsers, updateAdminUser } from "../lib/auth";
  import type { AdminUserSummary } from "../lib/editorialTypes";

  interface Props {
    open: boolean;
    currentUserId: string | null;
    onClose: () => void;
  }

  let { open, currentUserId, onClose }: Props = $props();

  let dialogEl: HTMLDialogElement | undefined = $state();
  let users: AdminUserSummary[] = $state([]);
  let loading = $state(false);
  let errorMsg = $state<string | null>(null);
  let busyUserId = $state<string | null>(null);
  let confirmDeleteId = $state<string | null>(null);

  async function refreshUsers() {
    loading = true;
    errorMsg = null;
    try {
      users = await listAdminUsers();
    } catch (err) {
      errorMsg = err instanceof Error ? err.message : "Failed to load users.";
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    if (!dialogEl) return;
    if (open) {
      confirmDeleteId = null;
      void refreshUsers();
      if (!dialogEl.open) {
        if (typeof dialogEl.showModal === "function") {
          dialogEl.showModal();
        } else {
          dialogEl.setAttribute("open", "");
        }
      }
    } else if (dialogEl.open) {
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

  async function toggleRole(target: AdminUserSummary) {
    errorMsg = null;
    busyUserId = target.user_id;
    try {
      const updated = await updateAdminUser(target.user_id, {
        role: target.role === "admin" ? "member" : "admin",
      });
      users = users.map((u) => (u.user_id === target.user_id ? { ...u, ...updated } : u));
    } catch (err) {
      errorMsg = err instanceof Error ? err.message : "Failed to update role.";
    } finally {
      busyUserId = null;
    }
  }

  async function toggleActive(target: AdminUserSummary) {
    errorMsg = null;
    busyUserId = target.user_id;
    try {
      const updated = await updateAdminUser(target.user_id, {
        is_active: !target.is_active,
      });
      users = users.map((u) => (u.user_id === target.user_id ? { ...u, ...updated } : u));
    } catch (err) {
      errorMsg = err instanceof Error ? err.message : "Failed to update account status.";
    } finally {
      busyUserId = null;
    }
  }

  async function confirmDelete(target: AdminUserSummary) {
    errorMsg = null;
    busyUserId = target.user_id;
    try {
      await deleteAdminUser(target.user_id);
      users = users.filter((u) => u.user_id !== target.user_id);
      confirmDeleteId = null;
    } catch (err) {
      errorMsg = err instanceof Error ? err.message : "Failed to delete user.";
    } finally {
      busyUserId = null;
    }
  }
</script>

<dialog
  bind:this={dialogEl}
  class="admin-dialog"
  closedby="any"
  aria-labelledby="admin-users-title"
  onclose={onClose}
>
  <div class="modal-head">
    <div>
      <h2 id="admin-users-title">Manage Users</h2>
      <p class="sub-line">{users.length} registered member{users.length === 1 ? "" : "s"}</p>
    </div>
    <button type="button" class="close-btn" onclick={onClose}>Close</button>
  </div>

  <div class="modal-body">
    {#if errorMsg}
      <p class="msg-error" role="alert">{errorMsg}</p>
    {/if}

    {#if loading && users.length === 0}
      <p class="empty">Loading members…</p>
    {:else if users.length === 0}
      <p class="empty">No registered members yet.</p>
    {:else}
      <div class="user-list">
        {#each users as u (u.user_id)}
          <div class="user-row" class:inactive={!u.is_active}>
            <div class="user-info">
              <div class="user-name-line">
                <strong>{u.display_name}</strong>
                {#if u.user_id === currentUserId}
                  <span class="tag you">You</span>
                {/if}
                <span class="tag" class:admin={u.role === "admin"}>
                  {u.role === "admin" ? "Admin" : "Member"}
                </span>
                {#if !u.is_active}
                  <span class="tag disabled">Disabled</span>
                {/if}
              </div>
              <div class="user-meta">
                <span>{u.email}</span>
                {#if u.study_focus}
                  <span>· {u.study_focus}</span>
                {/if}
                <span>· {u.annotations_count} notes</span>
                <span>· {u.personal_editorials_count} personal</span>
              </div>
            </div>

            <div class="user-actions">
              <button
                type="button"
                class="action-btn"
                disabled={busyUserId === u.user_id}
                onclick={() => toggleRole(u)}
              >
                {u.role === "admin" ? "Demote" : "Make Admin"}
              </button>
              <button
                type="button"
                class="action-btn"
                disabled={busyUserId === u.user_id}
                onclick={() => toggleActive(u)}
              >
                {u.is_active ? "Disable" : "Enable"}
              </button>
              {#if u.user_id !== currentUserId}
                {#if confirmDeleteId === u.user_id}
                  <button
                    type="button"
                    class="danger-confirm-btn"
                    disabled={busyUserId === u.user_id}
                    onclick={() => confirmDelete(u)}
                  >
                    Confirm Delete
                  </button>
                  <button
                    type="button"
                    class="action-btn"
                    onclick={() => (confirmDeleteId = null)}
                  >
                    Cancel
                  </button>
                {:else}
                  <button
                    type="button"
                    class="danger-btn"
                    disabled={busyUserId === u.user_id}
                    onclick={() => (confirmDeleteId = u.user_id)}
                  >
                    Delete
                  </button>
                {/if}
              {/if}
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </div>
</dialog>

<style>
  .admin-dialog {
    width: min(720px, 95vw);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 0;
    background: var(--surface);
    color: var(--ink);
  }

  .admin-dialog::backdrop {
    background: rgba(15, 20, 18, 0.45);
  }

  .modal-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    padding: 14px 18px;
    border-bottom: 1px solid var(--border);
  }

  .modal-head h2 {
    margin: 0;
    font-family: var(--font-serif);
    font-size: 1.25rem;
  }

  .sub-line {
    margin: 2px 0 0;
    color: var(--muted);
    font-size: 0.83rem;
  }

  .close-btn {
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    padding: 5px 10px;
    cursor: pointer;
    font-size: 0.85rem;
  }

  .modal-body {
    padding: 16px 18px 18px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    max-height: 75vh;
    overflow-y: auto;
  }

  .msg-error {
    margin: 0;
    padding: 8px 10px;
    border-radius: 6px;
    background: var(--crimson-soft);
    color: var(--crimson);
    font-size: 0.85rem;
  }

  .empty {
    margin: 0;
    color: var(--muted);
    text-align: center;
    padding: 20px 0;
  }

  .user-list {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .user-row {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg);
  }

  .user-row.inactive {
    opacity: 0.7;
  }

  .user-name-line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }

  .user-meta {
    margin-top: 3px;
    font-size: 0.82rem;
    color: var(--muted);
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .tag {
    font-size: 0.72rem;
    font-weight: 600;
    padding: 1px 7px;
    border-radius: 999px;
    background: var(--surface-muted);
    color: var(--muted);
  }

  .tag.admin {
    background: var(--brand-soft);
    color: var(--brand);
  }

  .tag.you {
    border: 1px solid var(--border);
  }

  .tag.disabled {
    background: var(--crimson-soft);
    color: var(--crimson);
  }

  .user-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .action-btn {
    padding: 5px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    color: var(--ink);
    font-size: 0.8rem;
    cursor: pointer;
  }

  .danger-btn {
    padding: 5px 10px;
    border: 1px solid var(--crimson);
    border-radius: 6px;
    background: transparent;
    color: var(--crimson);
    font-size: 0.8rem;
    cursor: pointer;
  }

  .danger-confirm-btn {
    padding: 5px 10px;
    border: none;
    border-radius: 6px;
    background: var(--crimson);
    color: #ffffff;
    font-size: 0.8rem;
    cursor: pointer;
  }
</style>
