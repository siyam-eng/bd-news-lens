<script lang="ts">
  import { onMount } from "svelte";
  import {
    confirmPasswordResetOtp,
    requestPasswordResetOtp,
    signInWithEmail,
    signUpWithEmail,
  } from "../lib/auth";
  import { getVisitorLocalSummary } from "../lib/visitorStore";

  type AuthModalMode = "signin" | "signup" | "reset";

  interface Props {
    open: boolean;
    initialMode?: AuthModalMode;
    onClose: () => void;
    onAuthenticated?: () => void;
  }

  let { open, initialMode = "signin", onClose, onAuthenticated }: Props = $props();

  let dialogEl: HTMLDialogElement | undefined = $state();
  let mode: AuthModalMode = $state("signin");
  let resetStep: "request" | "confirm" = $state("request");

  let name = $state("");
  let email = $state("");
  let password = $state("");
  let otp = $state("");
  let newPassword = $state("");
  let submitting = $state(false);
  let errorMsg = $state<string | null>(null);
  let infoMsg = $state<string | null>(null);
  let visitorSummary = $state({ studyStateCount: 0, annotationCount: 0 });

  $effect(() => {
    if (!dialogEl) return;
    if (open) {
      mode = initialMode;
      resetStep = "request";
      errorMsg = null;
      infoMsg = null;
      password = "";
      otp = "";
      newPassword = "";
      visitorSummary = getVisitorLocalSummary();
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

  function switchMode(next: AuthModalMode) {
    mode = next;
    resetStep = "request";
    errorMsg = null;
    infoMsg = null;
  }

  async function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    errorMsg = null;
    infoMsg = null;

    if (mode === "signin") {
      if (!email.trim() || !password) {
        errorMsg = "Please enter your email and password.";
        return;
      }
      submitting = true;
      try {
        await signInWithEmail({ email, password });
        onAuthenticated?.();
        onClose();
      } catch (err) {
        errorMsg = err instanceof Error ? err.message : "Sign-in failed.";
      } finally {
        submitting = false;
      }
      return;
    }

    if (mode === "signup") {
      if (!name.trim()) {
        errorMsg = "Please enter your display name.";
        return;
      }
      if (!email.trim()) {
        errorMsg = "Please enter your email address.";
        return;
      }
      if (password.length < 8) {
        errorMsg = "Password must be at least 8 characters.";
        return;
      }
      submitting = true;
      try {
        await signUpWithEmail({ name, email, password });
        onAuthenticated?.();
        onClose();
      } catch (err) {
        errorMsg = err instanceof Error ? err.message : "Account creation failed.";
      } finally {
        submitting = false;
      }
      return;
    }

    if (resetStep === "request") {
      if (!email.trim()) {
        errorMsg = "Please enter your account email.";
        return;
      }
      submitting = true;
      try {
        await requestPasswordResetOtp(email);
        resetStep = "confirm";
        infoMsg = "We sent a 6-digit verification code to your email.";
      } catch (err) {
        errorMsg = err instanceof Error ? err.message : "Could not send reset code.";
      } finally {
        submitting = false;
      }
      return;
    }

    if (!otp.trim() || newPassword.length < 8) {
      errorMsg = "Enter the 6-digit code and a new password (min 8 characters).";
      return;
    }
    submitting = true;
    try {
      await confirmPasswordResetOtp({ email, otp, password: newPassword });
      mode = "signin";
      resetStep = "request";
      password = "";
      otp = "";
      newPassword = "";
      infoMsg = "Password updated. Sign in with your new password.";
    } catch (err) {
      errorMsg = err instanceof Error ? err.message : "Could not reset password.";
    } finally {
      submitting = false;
    }
  }
</script>

<dialog
  bind:this={dialogEl}
  class="auth-dialog"
  closedby="any"
  aria-labelledby="auth-modal-title"
  onclose={onClose}
>
  <div class="modal-head">
    <h2 id="auth-modal-title">
      {mode === "signin"
        ? "Sign In"
        : mode === "signup"
          ? "Create Account"
          : "Reset Password"}
    </h2>
    <button type="button" class="close-btn" onclick={onClose}>Close</button>
  </div>

  <div class="modal-body">
    {#if visitorSummary.annotationCount > 0 || visitorSummary.studyStateCount > 0}
      <p class="sync-preview">
        You have
        {#if visitorSummary.annotationCount > 0}
          <strong>{visitorSummary.annotationCount}</strong> highlight{visitorSummary.annotationCount === 1 ? "" : "s"}
        {/if}
        {#if visitorSummary.annotationCount > 0 && visitorSummary.studyStateCount > 0}
          and
        {/if}
        {#if visitorSummary.studyStateCount > 0}
          <strong>{visitorSummary.studyStateCount}</strong> saved editorial status{visitorSummary.studyStateCount === 1 ? "" : "es"}
        {/if}
        in this browser — they will sync automatically once you sign in.
      </p>
    {/if}

    {#if errorMsg}
      <p class="msg-error" role="alert">{errorMsg}</p>
    {/if}
    {#if infoMsg}
      <p class="msg-info" role="status">{infoMsg}</p>
    {/if}

    <form class="auth-form" onsubmit={handleSubmit}>
      {#if mode === "signup"}
        <label class="field">
          <span>Display Name</span>
          <input
            type="text"
            bind:value={name}
            placeholder="e.g. Nadia Rahman"
            maxlength="80"
            required
          />
        </label>
      {/if}

      <label class="field">
        <span>Email</span>
        <input
          type="email"
          bind:value={email}
          placeholder="you@example.com"
          autocomplete="email"
          required
        />
      </label>

      {#if mode === "signin" || mode === "signup"}
        <label class="field">
          <span>Password</span>
          <input
            type="password"
            bind:value={password}
            placeholder={mode === "signup" ? "At least 8 characters" : "Enter your password"}
            autocomplete={mode === "signup" ? "new-password" : "current-password"}
            required
          />
        </label>
      {:else if resetStep === "confirm"}
        <label class="field">
          <span>6-digit Email Code</span>
          <input
            type="text"
            bind:value={otp}
            placeholder="123456"
            inputmode="numeric"
            required
          />
        </label>
        <label class="field">
          <span>New Password</span>
          <input
            type="password"
            bind:value={newPassword}
            placeholder="At least 8 characters"
            autocomplete="new-password"
            required
          />
        </label>
      {/if}

      <div class="form-actions">
        <button type="submit" class="primary-btn" disabled={submitting}>
          {#if submitting}
            Working…
          {:else if mode === "signin"}
            Sign In
          {:else if mode === "signup"}
            Create Account
          {:else if resetStep === "request"}
            Send Reset Code
          {:else}
            Set New Password
          {/if}
        </button>
      </div>
    </form>

    <div class="mode-links">
      {#if mode === "signin"}
        <button type="button" class="link-btn" onclick={() => switchMode("signup")}>
          Need an account? Sign up
        </button>
        <button type="button" class="link-btn" onclick={() => switchMode("reset")}>
          Forgot password?
        </button>
      {:else if mode === "signup"}
        <button type="button" class="link-btn" onclick={() => switchMode("signin")}>
          Already have an account? Sign in
        </button>
      {:else}
        <button type="button" class="link-btn" onclick={() => switchMode("signin")}>
          Back to sign in
        </button>
      {/if}
    </div>
  </div>
</dialog>

<style>
  .auth-dialog {
    width: min(440px, 92vw);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 0;
    background: var(--surface);
    color: var(--ink);
  }

  .auth-dialog::backdrop {
    background: rgba(15, 20, 18, 0.45);
  }

  .modal-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 14px 18px;
    border-bottom: 1px solid var(--border);
  }

  .modal-head h2 {
    margin: 0;
    font-family: var(--font-serif);
    font-size: 1.2rem;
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
  }

  .sync-preview {
    margin: 0;
    padding: 9px 12px;
    border-radius: 8px;
    background: var(--brand-soft);
    color: var(--ink);
    font-size: 0.85rem;
    line-height: 1.45;
  }

  .msg-error {
    margin: 0;
    padding: 8px 10px;
    border-radius: 6px;
    background: var(--crimson-soft);
    color: var(--crimson);
    font-size: 0.85rem;
  }

  .msg-info {
    margin: 0;
    padding: 8px 10px;
    border-radius: 6px;
    background: var(--brand-soft);
    color: var(--brand);
    font-size: 0.85rem;
  }

  .auth-form {
    display: flex;
    flex-direction: column;
    gap: 11px;
  }

  .field {
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 0.85rem;
  }

  .field span {
    font-weight: 600;
    color: var(--muted);
  }

  .field input {
    padding: 8px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    color: var(--ink);
    font-size: 0.92rem;
  }

  .form-actions {
    margin-top: 4px;
  }

  .primary-btn {
    width: 100%;
    padding: 9px 14px;
    border: none;
    border-radius: 7px;
    background: var(--brand);
    color: #ffffff;
    font-weight: 600;
    font-size: 0.92rem;
    cursor: pointer;
  }

  .primary-btn:disabled {
    opacity: 0.7;
    cursor: progress;
  }

  .mode-links {
    display: flex;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 8px;
    padding-top: 4px;
  }

  .link-btn {
    border: none;
    background: transparent;
    padding: 0;
    color: var(--brand);
    font-size: 0.84rem;
    cursor: pointer;
    text-decoration: underline;
  }
</style>
