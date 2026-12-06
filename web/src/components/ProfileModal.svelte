<script lang="ts">
  import { onMount } from "svelte";
  import {
    changeMyPassword,
    deleteMyAccount,
    signOut,
    updateMyProfile,
  } from "../lib/auth";
  import type { AuthMode, UserProfile } from "../lib/editorialTypes";

  interface Props {
    open: boolean;
    user: UserProfile | null;
    authMode: AuthMode;
    onClose: () => void;
  }

  let { open, user, authMode, onClose }: Props = $props();

  let dialogEl: HTMLDialogElement | undefined = $state();
  let displayName = $state("");
  let bio = $state("");
  let studyFocus = $state("");
  let savingProfile = $state(false);
  let profileMsg = $state<string | null>(null);
  let profileErr = $state<string | null>(null);

  let currentPassword = $state("");
  let newPassword = $state("");
  let changingPassword = $state(false);
  let pwMsg = $state<string | null>(null);
  let pwErr = $state<string | null>(null);

  let confirmDelete = $state(false);
  let deletingAccount = $state(false);
  let deleteErr = $state<string | null>(null);

  $effect(() => {
    if (!dialogEl) return;
    if (open) {
      displayName = user?.display_name ?? "";
      bio = user?.bio ?? "";
      studyFocus = user?.study_focus ?? "";
      profileMsg = null;
      profileErr = null;
      currentPassword = "";
      newPassword = "";
      pwMsg = null;
      pwErr = null;
      confirmDelete = false;
      deleteErr = null;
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

  async function handleSaveProfile(e: SubmitEvent) {
    e.preventDefault();
    profileMsg = null;
    profileErr = null;
    if (!displayName.trim()) {
      profileErr = "Display name cannot be empty.";
      return;
    }
    savingProfile = true;
    try {
      await updateMyProfile({
        display_name: displayName.trim(),
        bio: bio.trim(),
        study_focus: studyFocus.trim(),
      });
      profileMsg = "Profile saved.";
    } catch (err) {
      profileErr = err instanceof Error ? err.message : "Could not save profile.";
    } finally {
      savingProfile = false;
    }
  }

  async function handleChangePassword(e: SubmitEvent) {
    e.preventDefault();
    pwMsg = null;
    pwErr = null;
    if (!currentPassword || newPassword.length < 8) {
      pwErr = "Enter current password and a new password (min 8 characters).";
      return;
    }
    changingPassword = true;
    try {
      await changeMyPassword({ currentPassword, newPassword });
      currentPassword = "";
      newPassword = "";
      pwMsg = "Password updated.";
    } catch (err) {
      pwErr = err instanceof Error ? err.message : "Could not change password.";
    } finally {
      changingPassword = false;
    }
  }

  async function handleSignOut() {
    await signOut();
    onClose();
  }

  async function handleDeleteAccount() {
    deleteErr = null;
    deletingAccount = true;
    try {
      await deleteMyAccount();
      onClose();
    } catch (err) {
      deleteErr = err instanceof Error ? err.message : "Could not delete account.";
    } finally {
      deletingAccount = false;
    }
  }
</script>

<dialog
  bind:this={dialogEl}
  class="profile-dialog"
  closedby="any"
  aria-labelledby="profile-modal-title"
  onclose={onClose}
>
  <div class="modal-head">
    <div>
      <h2 id="profile-modal-title">Profile</h2>
      {#if user}
        <p class="sub-line">
          {user.email} · <span class="role-badge">{user.role === "admin" ? "Admin" : "Member"}</span>
        </p>
      {/if}
    </div>
    <button type="button" class="close-btn" onclick={onClose}>Close</button>
  </div>

  <div class="modal-body">
    <form class="section-form" onsubmit={handleSaveProfile}>
      <label class="field">
        <span>Display Name</span>
        <input type="text" bind:value={displayName} maxlength="80" required />
      </label>

      <label class="field">
        <span>Reading Focus (optional)</span>
        <input
          type="text"
          bind:value={studyFocus}
          placeholder="e.g. Policy, Economics, International Affairs"
          maxlength="100"
        />
      </label>

      <label class="field">
        <span>Bio / Tagline (optional)</span>
        <textarea
          rows="2"
          bind:value={bio}
          placeholder="Short note about your reading focus..."
          maxlength="280"
        ></textarea>
      </label>

      {#if profileErr}
        <p class="msg-error" role="alert">{profileErr}</p>
      {/if}
      {#if profileMsg}
        <p class="msg-info" role="status">{profileMsg}</p>
      {/if}

      <div class="row-actions">
        <button type="submit" class="primary-btn" disabled={savingProfile}>
          {savingProfile ? "Saving…" : "Save Profile"}
        </button>
        <button type="button" class="secondary-btn" onclick={handleSignOut}>
          Sign Out
        </button>
      </div>
    </form>

    {#if authMode === "neon"}
      <hr class="sep" />
      <form class="section-form" onsubmit={handleChangePassword}>
        <h3>Change Password</h3>
        <label class="field">
          <span>Current Password</span>
          <input type="password" bind:value={currentPassword} autocomplete="current-password" />
        </label>
        <label class="field">
          <span>New Password</span>
          <input
            type="password"
            bind:value={newPassword}
            placeholder="At least 8 characters"
            autocomplete="new-password"
          />
        </label>
        {#if pwErr}
          <p class="msg-error" role="alert">{pwErr}</p>
        {/if}
        {#if pwMsg}
          <p class="msg-info" role="status">{pwMsg}</p>
        {/if}
        <button type="submit" class="secondary-btn" disabled={changingPassword}>
          {changingPassword ? "Updating…" : "Update Password"}
        </button>
      </form>
    {/if}

    <hr class="sep" />
    <div class="danger-zone">
      <h3>Delete Account</h3>
      <p class="danger-note">
        Permanently removes your Profile, Study State, Annotations, and Personal Editorials.
      </p>
      {#if deleteErr}
        <p class="msg-error" role="alert">{deleteErr}</p>
      {/if}
      {#if !confirmDelete}
        <button
          type="button"
          class="danger-btn"
          onclick={() => (confirmDelete = true)}
        >
          Delete My Account
        </button>
      {:else}
        <div class="row-actions">
          <button
            type="button"
            class="danger-confirm-btn"
            disabled={deletingAccount}
            onclick={handleDeleteAccount}
          >
            {deletingAccount ? "Deleting…" : "Confirm Permanent Delete"}
          </button>
          <button
            type="button"
            class="secondary-btn"
            disabled={deletingAccount}
            onclick={() => (confirmDelete = false)}
          >
            Cancel
          </button>
        </div>
      {/if}
    </div>
  </div>
</dialog>

<style>
  .profile-dialog {
    width: min(500px, 94vw);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 0;
    background: var(--surface);
    color: var(--ink);
  }

  .profile-dialog::backdrop {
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

  .role-badge {
    display: inline-block;
    padding: 1px 6px;
    border-radius: 999px;
    background: var(--brand-soft);
    color: var(--brand);
    font-weight: 600;
    font-size: 0.76rem;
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
    gap: 14px;
    max-height: 80vh;
    overflow-y: auto;
  }

  .section-form {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .section-form h3,
  .danger-zone h3 {
    margin: 0;
    font-size: 0.95rem;
  }

  .field {
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 0.85rem;
  }

  .field span {
    color: var(--muted);
    font-weight: 600;
  }

  .field input,
  .field textarea {
    padding: 8px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    color: var(--ink);
    font-size: 0.9rem;
    font-family: inherit;
  }

  .row-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .primary-btn {
    padding: 8px 14px;
    border: none;
    border-radius: 6px;
    background: var(--brand);
    color: #ffffff;
    font-weight: 600;
    cursor: pointer;
  }

  .secondary-btn {
    padding: 8px 14px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    color: var(--ink);
    font-weight: 500;
    cursor: pointer;
  }

  .danger-btn {
    padding: 7px 12px;
    border: 1px solid var(--crimson);
    border-radius: 6px;
    background: transparent;
    color: var(--crimson);
    font-weight: 600;
    cursor: pointer;
  }

  .danger-confirm-btn {
    padding: 7px 12px;
    border: none;
    border-radius: 6px;
    background: var(--crimson);
    color: #ffffff;
    font-weight: 600;
    cursor: pointer;
  }

  .danger-note {
    margin: 4px 0 8px;
    color: var(--muted);
    font-size: 0.83rem;
  }

  .sep {
    border: none;
    border-top: 1px solid var(--border);
    margin: 2px 0;
  }

  .msg-error {
    margin: 0;
    padding: 7px 10px;
    border-radius: 6px;
    background: var(--crimson-soft);
    color: var(--crimson);
    font-size: 0.84rem;
  }

  .msg-info {
    margin: 0;
    padding: 7px 10px;
    border-radius: 6px;
    background: var(--brand-soft);
    color: var(--brand);
    font-size: 0.84rem;
  }
</style>
