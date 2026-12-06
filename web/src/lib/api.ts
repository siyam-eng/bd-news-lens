import { getAuthHeaders } from "./auth";
import type { DigestV1, LocalStatus } from "./types";

export async function loadDigest(bustCache = false): Promise<DigestV1> {
  const url = bustCache ? `./data/digest.json?t=${Date.now()}` : "./data/digest.json";
  const resp = await fetch(url, {
    headers: { Accept: "application/json" },
  });
  if (!resp.ok) {
    throw new Error(`Failed to load digest.json (${resp.status})`);
  }
  return (await resp.json()) as DigestV1;
}

export async function detectLocalMode(timeoutMs = 1500): Promise<LocalStatus | null> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const headers = await getAuthHeaders({ Accept: "application/json" });
    const resp = await fetch("./api/status", {
      headers,
      signal: controller.signal,
    });
    if (!resp.ok) return null;
    const contentType = resp.headers.get("content-type") ?? "";
    if (!contentType.includes("application/json")) return null;
    const data = (await resp.json()) as Partial<LocalStatus>;
    if (data.mode !== "local") return null;
    return data as LocalStatus;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

export async function triggerRefresh(noLlm = false): Promise<{ started: boolean; conflict?: boolean }> {
  const headers = await getAuthHeaders({ "Content-Type": "application/json" });
  const resp = await fetch("./api/refresh", {
    method: "POST",
    headers,
    body: JSON.stringify({ no_llm: noLlm }),
  });
  if (resp.status === 409) {
    return { started: false, conflict: true };
  }
  if (!resp.ok) {
    throw new Error(`Refresh request failed (${resp.status})`);
  }
  return { started: true };
}
