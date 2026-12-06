import { createInternalNeonAuth } from "@neon/auth";
import { BetterAuthVanillaAdapter } from "@neon/auth/vanilla/adapters";
import type {
  AdminUserSummary,
  AuthConfig,
  AuthMode,
  AuthState,
  SyncVisitorResponse,
  UserProfile,
  UserRole,
} from "./editorialTypes";
import {
  buildVisitorSyncPayload,
  clearVisitorLocalData,
  hasVisitorLocalData,
} from "./visitorStore";

type AuthListener = (state: AuthState) => void;
type BoundaryListener = () => void;

function createNeonBundle(url: string) {
  return createInternalNeonAuth(url, {
    adapter: BetterAuthVanillaAdapter(),
  });
}

type NeonBundle = ReturnType<typeof createNeonBundle>;
type NeonClient = NeonBundle["adapter"];

const LOCAL_FALLBACK_ADMIN: UserProfile = {
  user_id: "local-admin",
  email: "local@bdnews.local",
  display_name: "Local Admin",
  bio: "",
  study_focus: "",
  role: "admin",
  is_active: true,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

const INITIAL_STATE: AuthState = {
  ready: false,
  authMode: "local_bypass",
  neonAuthUrl: null,
  user: null,
  isAuthenticated: false,
  isAdmin: false,
  syncNotice: null,
  syncRevision: 0,
};

let currentState: AuthState = { ...INITIAL_STATE };
const listeners = new Set<AuthListener>();
const boundaryListeners = new Set<BoundaryListener>();

let neonBundle: NeonBundle | null = null;
let neonClient: NeonClient | null = null;
let cachedJwt: string | null = null;
let cachedJwtExpSec = 0;
let initPromise: Promise<AuthState> | null = null;
let tokenPromise: Promise<string | null> | null = null;

function emit(): void {
  const snapshot = { ...currentState };
  for (const listener of listeners) {
    listener(snapshot);
  }
}

function notifyAuthBoundary(): void {
  for (const listener of boundaryListeners) {
    listener();
  }
}

function setState(patch: Partial<AuthState>): AuthState {
  const nextUser = patch.user !== undefined ? patch.user : currentState.user;
  currentState = {
    ...currentState,
    ...patch,
    user: nextUser,
    isAuthenticated: Boolean(nextUser),
    isAdmin: Boolean(nextUser && nextUser.role === "admin"),
  };
  emit();
  return { ...currentState };
}

function parseJwtExpSeconds(token: string): number {
  try {
    const parts = token.split(".");
    if (parts.length < 2) return 0;
    const b64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = b64.padEnd(Math.ceil(b64.length / 4) * 4, "=");
    const json = atob(padded);
    const payload = JSON.parse(json) as { exp?: number };
    return typeof payload.exp === "number" ? payload.exp : 0;
  } catch {
    return 0;
  }
}

function setCachedJwt(token: string | null): void {
  cachedJwt = token;
  cachedJwtExpSec = token ? parseJwtExpSeconds(token) : 0;
}

function isCachedJwtFresh(): boolean {
  if (!cachedJwt) return false;
  if (!cachedJwtExpSec) return true;
  return Date.now() / 1000 < cachedJwtExpSec - 30;
}

function extractApiError(payload: unknown, fallback: string): string {
  if (payload && typeof payload === "object") {
    const obj = payload as { detail?: unknown; message?: unknown; error?: unknown };
    if (typeof obj.detail === "string" && obj.detail.trim()) return obj.detail;
    if (typeof obj.message === "string" && obj.message.trim()) return obj.message;
    if (obj.error && typeof obj.error === "object") {
      const errObj = obj.error as { message?: unknown };
      if (typeof errObj.message === "string" && errObj.message.trim()) return errObj.message;
    }
  }
  return fallback;
}

async function readErrorMessage(resp: Response, fallback: string): Promise<string> {
  try {
    const ct = resp.headers.get("content-type") ?? "";
    if (ct.includes("application/json")) {
      const data = await resp.json();
      return extractApiError(data, fallback);
    }
    const text = await resp.text();
    return text.trim() || fallback;
  } catch {
    return fallback;
  }
}

function getOrCreateNeonClient(url: string): NeonClient {
  if (!neonBundle || !neonClient || currentState.neonAuthUrl !== url) {
    neonBundle = createNeonBundle(url);
    neonClient = neonBundle.adapter;
  }
  return neonClient;
}

export function getAuthState(): AuthState {
  return { ...currentState };
}

export function subscribeAuth(listener: AuthListener): () => void {
  listeners.add(listener);
  listener({ ...currentState });
  return () => {
    listeners.delete(listener);
  };
}

export function onAuthBoundary(listener: BoundaryListener): () => void {
  boundaryListeners.add(listener);
  return () => {
    boundaryListeners.delete(listener);
  };
}

export function getAccessToken(): string | null {
  return isCachedJwtFresh() ? cachedJwt : null;
}

export async function ensureAccessToken(): Promise<string | null> {
  if (isCachedJwtFresh()) return cachedJwt;
  if (!neonBundle) return null;
  if (tokenPromise) return tokenPromise;

  tokenPromise = (async () => {
    try {
      const nextToken = await neonBundle!.getJWTToken();
      setCachedJwt(nextToken);
      return nextToken;
    } catch {
      setCachedJwt(null);
      return null;
    } finally {
      tokenPromise = null;
    }
  })();

  return tokenPromise;
}

export async function getAuthHeaders(extra: Record<string, string> = {}): Promise<Record<string, string>> {
  const token = await ensureAccessToken();
  if (!token) return { ...extra };
  return {
    ...extra,
    Authorization: `Bearer ${token}`,
  };
}

async function fetchBackendMe(token: string | null): Promise<UserProfile | null> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;

  const resp = await fetch("./api/auth/me", { headers });
  if (!resp.ok) {
    if (resp.status === 401) return null;
    if (resp.status === 403) {
      throw new Error(await readErrorMessage(resp, "Your account is deactivated."));
    }
    throw new Error(await readErrorMessage(resp, `Auth check failed (${resp.status})`));
  }
  const ct = resp.headers.get("content-type") ?? "";
  if (!ct.includes("application/json")) return null;
  const data = (await resp.json()) as { authenticated?: boolean; user?: UserProfile | null };
  return data.authenticated && data.user ? data.user : null;
}

interface VisitorSyncOutcome {
  result: SyncVisitorResponse | null;
  notice: string | null;
}

const SYNC_FAILED_NOTICE =
  "Could not sync your local browser notes yet — they are still saved in this browser.";

async function runVisitorSync(token: string | null): Promise<VisitorSyncOutcome> {
  if (!hasVisitorLocalData()) return { result: null, notice: null };
  const payload = buildVisitorSyncPayload();
  if (payload.study_states.length === 0 && payload.annotations.length === 0) {
    return { result: null, notice: null };
  }

  try {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      Accept: "application/json",
    };
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
    const resp = await fetch("./api/auth/sync-visitor", {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
    if (!resp.ok) {
      return { result: null, notice: SYNC_FAILED_NOTICE };
    }
    const result = (await resp.json()) as SyncVisitorResponse;
    clearVisitorLocalData();
    const parts: string[] = [];
    if (result.synced_annotations > 0) {
      parts.push(
        `${result.synced_annotations} highlight${result.synced_annotations === 1 ? "" : "s"}`
      );
    }
    if (result.synced_study_states > 0) {
      parts.push(
        `${result.synced_study_states} saved editorial status${result.synced_study_states === 1 ? "" : "es"}`
      );
    }
    return {
      result,
      notice:
        parts.length > 0
          ? `Synced ${parts.join(" and ")} from this browser to your account.`
          : null,
    };
  } catch {
    return { result: null, notice: SYNC_FAILED_NOTICE };
  }
}

export async function syncVisitorLocalDataToServer(): Promise<SyncVisitorResponse | null> {
  if (!currentState.isAuthenticated || !hasVisitorLocalData()) return null;
  const token = currentState.authMode === "neon" ? await ensureAccessToken() : null;
  const { result, notice } = await runVisitorSync(token);
  if (result !== null) {
    notifyAuthBoundary();
    setState({
      syncNotice: notice,
      syncRevision: currentState.syncRevision + 1,
    });
  } else if (notice !== null) {
    setState({ syncNotice: notice });
  }
  return result;
}

export function clearSyncNotice(): void {
  setState({ syncNotice: null });
}

export async function initAuth(force = false): Promise<AuthState> {
  if (initPromise && !force) return initPromise;

  initPromise = (async () => {
    let authMode: AuthMode = "local_bypass";
    let neonAuthUrl: string | null = null;

    try {
      const cfgResp = await fetch("./api/auth/config", {
        headers: { Accept: "application/json" },
      });
      if (!cfgResp.ok) {
        // Backward-compatible fallback when /api/auth/config is absent in minimal stubs.
        setCachedJwt(null);
        return setState({
          ready: true,
          authMode: "local_bypass",
          neonAuthUrl: null,
          user: LOCAL_FALLBACK_ADMIN,
        });
      }
      const ct = cfgResp.headers.get("content-type") ?? "";
      if (!ct.includes("application/json")) {
        setCachedJwt(null);
        return setState({
          ready: true,
          authMode: "local_bypass",
          neonAuthUrl: null,
          user: LOCAL_FALLBACK_ADMIN,
        });
      }
      const cfg = (await cfgResp.json()) as Partial<AuthConfig>;
      authMode = cfg.auth_mode === "neon" ? "neon" : "local_bypass";
      neonAuthUrl = cfg.neon_auth_url ?? null;
    } catch {
      setCachedJwt(null);
      return setState({
        ready: true,
        authMode: "local_bypass",
        neonAuthUrl: null,
        user: LOCAL_FALLBACK_ADMIN,
      });
    }

    if (authMode === "local_bypass") {
      setCachedJwt(null);
      try {
        const user = await fetchBackendMe(null);
        const syncOutcome =
          user && hasVisitorLocalData() ? await runVisitorSync(null) : null;
        if (user || syncOutcome?.result) {
          notifyAuthBoundary();
        }
        return setState({
          ready: true,
          authMode: "local_bypass",
          neonAuthUrl: null,
          user,
          syncNotice: syncOutcome ? syncOutcome.notice : currentState.syncNotice,
          syncRevision: syncOutcome?.result
            ? currentState.syncRevision + 1
            : currentState.syncRevision,
        });
      } catch {
        return setState({
          ready: true,
          authMode: "local_bypass",
          neonAuthUrl: null,
          user: null,
        });
      }
    }

    if (!neonAuthUrl) {
      setCachedJwt(null);
      return setState({
        ready: true,
        authMode: "neon",
        neonAuthUrl: null,
        user: null,
      });
    }

    try {
      const client = getOrCreateNeonClient(neonAuthUrl);
      const sessionRes = (await client.getSession()) as {
        data?: { session?: unknown; user?: unknown } | null;
      };
      if (!sessionRes?.data?.session) {
        setCachedJwt(null);
        return setState({
          ready: true,
          authMode: "neon",
          neonAuthUrl,
          user: null,
        });
      }

      const token = await ensureAccessToken();
      if (!token) {
        return setState({
          ready: true,
          authMode: "neon",
          neonAuthUrl,
          user: null,
        });
      }
      const user = await fetchBackendMe(token);
      const syncOutcome =
        user && hasVisitorLocalData() ? await runVisitorSync(token) : null;
      if (user || syncOutcome?.result) {
        notifyAuthBoundary();
      }
      return setState({
        ready: true,
        authMode: "neon",
        neonAuthUrl,
        user,
        syncNotice: syncOutcome ? syncOutcome.notice : currentState.syncNotice,
        syncRevision: syncOutcome?.result
          ? currentState.syncRevision + 1
          : currentState.syncRevision,
      });
    } catch {
      setCachedJwt(null);
      return setState({
        ready: true,
        authMode: "neon",
        neonAuthUrl,
        user: null,
      });
    }
  })();

  try {
    return await initPromise;
  } finally {
    initPromise = null;
  }
}

export async function signUpWithEmail(input: {
  name: string;
  email: string;
  password: string;
}): Promise<UserProfile> {
  if (!currentState.neonAuthUrl) {
    throw new Error("Account registration requires Neon Auth configuration.");
  }
  const client = getOrCreateNeonClient(currentState.neonAuthUrl);
  const res = (await client.signUp.email({
    name: input.name.trim(),
    email: input.email.trim(),
    password: input.password,
  })) as { data?: unknown; error?: { message?: string } | null };

  if (res?.error) {
    throw new Error(res.error.message || "Could not create account.");
  }

  setCachedJwt(null);
  const token = await ensureAccessToken();
  if (!token) {
    throw new Error("Signed up, but could not obtain an access token. Please try signing in.");
  }
  const user = await fetchBackendMe(token);
  if (!user) {
    throw new Error("Could not load member profile after sign-up.");
  }
  const syncOutcome = hasVisitorLocalData() ? await runVisitorSync(token) : null;
  notifyAuthBoundary();
  setState({
    ready: true,
    user,
    syncNotice: syncOutcome ? syncOutcome.notice : null,
    syncRevision: syncOutcome?.result
      ? currentState.syncRevision + 1
      : currentState.syncRevision,
  });
  return user;
}

export async function signInWithEmail(input: {
  email: string;
  password: string;
}): Promise<UserProfile> {
  if (!currentState.neonAuthUrl) {
    throw new Error("Sign-in requires Neon Auth configuration.");
  }
  const client = getOrCreateNeonClient(currentState.neonAuthUrl);
  const res = (await client.signIn.email({
    email: input.email.trim(),
    password: input.password,
  })) as { data?: unknown; error?: { message?: string } | null };

  if (res?.error) {
    throw new Error(res.error.message || "Invalid email or password.");
  }

  setCachedJwt(null);
  const token = await ensureAccessToken();
  if (!token) {
    throw new Error("Signed in, but could not obtain an access token.");
  }
  const user = await fetchBackendMe(token);
  if (!user) {
    throw new Error("Could not load member profile.");
  }
  const syncOutcome = hasVisitorLocalData() ? await runVisitorSync(token) : null;
  notifyAuthBoundary();
  setState({
    ready: true,
    user,
    syncNotice: syncOutcome ? syncOutcome.notice : null,
    syncRevision: syncOutcome?.result
      ? currentState.syncRevision + 1
      : currentState.syncRevision,
  });
  return user;
}

export async function requestPasswordResetOtp(email: string): Promise<void> {
  if (!currentState.neonAuthUrl) {
    throw new Error("Password reset requires Neon Auth configuration.");
  }
  const client = getOrCreateNeonClient(currentState.neonAuthUrl);
  const otpApi = (client as unknown as {
    emailOtp?: {
      requestPasswordReset?: (body: {
        email: string;
      }) => Promise<{ error?: { message?: string } | null }>;
    };
    forgetPassword?: {
      emailOtp?: (body: {
        email: string;
      }) => Promise<{ error?: { message?: string } | null }>;
    };
  });
  const fn = otpApi.emailOtp?.requestPasswordReset ?? otpApi.forgetPassword?.emailOtp;
  if (!fn) {
    throw new Error("Password reset OTP is unavailable.");
  }
  const res = await fn({ email: email.trim() });
  if (res?.error) {
    throw new Error(res.error.message || "Could not send password reset code.");
  }
}

export async function confirmPasswordResetOtp(input: {
  email: string;
  otp: string;
  password: string;
}): Promise<void> {
  if (!currentState.neonAuthUrl) {
    throw new Error("Password reset requires Neon Auth configuration.");
  }
  const client = getOrCreateNeonClient(currentState.neonAuthUrl);
  const otpApi = (client as unknown as {
    emailOtp?: {
      resetPassword?: (body: {
        email: string;
        otp: string;
        password: string;
      }) => Promise<{ error?: { message?: string } | null }>;
    };
  });
  if (!otpApi.emailOtp?.resetPassword) {
    throw new Error("Password reset confirmation is unavailable.");
  }
  const res = await otpApi.emailOtp.resetPassword({
    email: input.email.trim(),
    otp: input.otp.trim(),
    password: input.password,
  });
  if (res?.error) {
    throw new Error(res.error.message || "Invalid or expired reset code.");
  }
}

export async function signOut(): Promise<void> {
  if (neonClient) {
    try {
      await neonClient.signOut();
    } catch {
      // Clear local session state even if remote signOut fails.
    }
  }
  setCachedJwt(null);
  notifyAuthBoundary();
  setState({ user: null, syncNotice: null });
}

export async function updateMyProfile(input: {
  display_name?: string;
  bio?: string;
  study_focus?: string;
}): Promise<UserProfile> {
  const headers = await getAuthHeaders({
    "Content-Type": "application/json",
    Accept: "application/json",
  });
  const resp = await fetch("./api/auth/profile", {
    method: "PATCH",
    headers,
    body: JSON.stringify(input),
  });
  if (!resp.ok) {
    throw new Error(await readErrorMessage(resp, `Failed to update profile (${resp.status})`));
  }
  const updated = (await resp.json()) as UserProfile;
  setState({ user: updated });
  return updated;
}

export async function changeMyPassword(input: {
  currentPassword: string;
  newPassword: string;
}): Promise<void> {
  if (!currentState.neonAuthUrl) {
    throw new Error("Password changes are only available when signed in with Neon Auth.");
  }
  const client = getOrCreateNeonClient(currentState.neonAuthUrl);
  const res = (await client.changePassword({
    currentPassword: input.currentPassword,
    newPassword: input.newPassword,
    revokeOtherSessions: false,
  })) as { error?: { message?: string } | null };
  if (res?.error) {
    throw new Error(res.error.message || "Could not change password.");
  }
}

export async function deleteMyAccount(): Promise<void> {
  const headers = await getAuthHeaders({ Accept: "application/json" });
  const resp = await fetch("./api/auth/account", {
    method: "DELETE",
    headers,
  });
  if (!resp.ok) {
    throw new Error(await readErrorMessage(resp, `Failed to delete account (${resp.status})`));
  }
  if (neonClient) {
    try {
      await neonClient.deleteUser();
    } catch {
      // Backend profile + study data are already removed; still clear local session.
    }
  }
  setCachedJwt(null);
  notifyAuthBoundary();
  setState({ user: null, syncNotice: null });
}

export async function listAdminUsers(): Promise<AdminUserSummary[]> {
  const headers = await getAuthHeaders({ Accept: "application/json" });
  const resp = await fetch("./api/admin/users", { headers });
  if (!resp.ok) {
    throw new Error(await readErrorMessage(resp, `Failed to load users (${resp.status})`));
  }
  return (await resp.json()) as AdminUserSummary[];
}

export async function updateAdminUser(
  userId: string,
  input: { role?: UserRole; is_active?: boolean }
): Promise<UserProfile> {
  const headers = await getAuthHeaders({
    "Content-Type": "application/json",
    Accept: "application/json",
  });
  const resp = await fetch(`./api/admin/users/${encodeURIComponent(userId)}`, {
    method: "PATCH",
    headers,
    body: JSON.stringify(input),
  });
  if (!resp.ok) {
    throw new Error(await readErrorMessage(resp, `Failed to update user (${resp.status})`));
  }
  const updated = (await resp.json()) as UserProfile;
  if (currentState.user && currentState.user.user_id === updated.user_id) {
    setState({ user: updated });
  }
  return updated;
}

export async function deleteAdminUser(userId: string): Promise<void> {
  const headers = await getAuthHeaders({ Accept: "application/json" });
  const resp = await fetch(`./api/admin/users/${encodeURIComponent(userId)}`, {
    method: "DELETE",
    headers,
  });
  if (!resp.ok) {
    throw new Error(await readErrorMessage(resp, `Failed to delete user (${resp.status})`));
  }
}

export function setAuthStateForTest(patch: Partial<AuthState>): AuthState {
  return setState({ ready: true, ...patch });
}

export function resetAuthState(): void {
  neonBundle = null;
  neonClient = null;
  setCachedJwt(null);
  initPromise = null;
  tokenPromise = null;
  currentState = { ...INITIAL_STATE };
  emit();
}
