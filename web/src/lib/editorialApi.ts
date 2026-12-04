import type {
  AnnotationListResponse,
  CreateAnnotationInput,
  CreateManualEditorialInput,
  EditorialAnnotation,
  EditorialArticleDetail,
  EditorialListResponse,
  EditorialsMeta,
  ImportUrlInput,
  ImportUrlPreview,
  ListAnnotationsParams,
  ListEditorialsParams,
  UpdateAnnotationInput,
  UpdateEditorialInput,
} from "./editorialTypes";

function buildQuery(params?: Record<string, string | number | boolean | undefined | null>): string {
  if (!params) return "";
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

async function extractErrorMessage(resp: Response, fallback: string): Promise<string> {
  try {
    const contentType = resp.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      const payload = (await resp.json()) as { detail?: unknown; message?: unknown };
      if (typeof payload.detail === "string" && payload.detail.trim()) {
        return payload.detail;
      }
      if (typeof payload.message === "string" && payload.message.trim()) {
        return payload.message;
      }
    }
  } catch {
    // Ignore parse failures and fall back to status text.
  }
  return `${fallback} (${resp.status})`;
}

async function requestJson<T>(url: string, init?: RequestInit, fallback = "Request failed"): Promise<T> {
  const resp = await fetch(url, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });
  if (!resp.ok) {
    throw new Error(await extractErrorMessage(resp, fallback));
  }
  return (await resp.json()) as T;
}

export async function fetchEditorialsMeta(): Promise<EditorialsMeta> {
  return requestJson<EditorialsMeta>("./api/editorials/meta", undefined, "Failed to load editorials metadata");
}

export async function listEditorials(params?: ListEditorialsParams): Promise<EditorialListResponse> {
  const qs = buildQuery(params as Record<string, string | number | boolean | undefined | null>);
  return requestJson<EditorialListResponse>(
    `./api/editorials${qs}`,
    undefined,
    "Failed to load editorials"
  );
}

export async function getEditorial(articleId: string): Promise<EditorialArticleDetail> {
  return requestJson<EditorialArticleDetail>(
    `./api/editorials/${encodeURIComponent(articleId)}`,
    undefined,
    "Failed to load editorial"
  );
}

export async function refreshEditorials(): Promise<{ started: boolean; conflict?: boolean }> {
  const resp = await fetch("./api/editorials/refresh", {
    method: "POST",
    headers: { Accept: "application/json" },
  });
  if (resp.status === 409) {
    return { started: false, conflict: true };
  }
  if (!resp.ok) {
    throw new Error(await extractErrorMessage(resp, "Editorial refresh failed"));
  }
  return { started: true };
}

export async function triggerEditorialGrading(input?: {
  force_regrade?: boolean;
  max_articles?: number;
}): Promise<{ started: boolean; conflict?: boolean }> {
  const resp = await fetch("./api/editorials/grade", {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
    },
    body: JSON.stringify(input ?? {}),
  });
  if (resp.status === 409) {
    return { started: false, conflict: true };
  }
  if (!resp.ok) {
    throw new Error(await extractErrorMessage(resp, "Editorial grading failed"));
  }
  return { started: true };
}

export async function createManualEditorial(
  input: CreateManualEditorialInput
): Promise<EditorialArticleDetail> {
  return requestJson<EditorialArticleDetail>(
    "./api/editorials/manual",
    {
      method: "POST",
      body: JSON.stringify(input),
    },
    "Failed to save editorial"
  );
}

export async function importEditorialUrl(
  input: ImportUrlInput & { save: true }
): Promise<EditorialArticleDetail>;
export async function importEditorialUrl(
  input: ImportUrlInput & { save?: false }
): Promise<ImportUrlPreview>;
export async function importEditorialUrl(
  input: ImportUrlInput
): Promise<ImportUrlPreview | EditorialArticleDetail>;
export async function importEditorialUrl(
  input: ImportUrlInput
): Promise<ImportUrlPreview | EditorialArticleDetail> {
  return requestJson<ImportUrlPreview | EditorialArticleDetail>(
    "./api/editorials/import-url",
    {
      method: "POST",
      body: JSON.stringify(input),
    },
    "Failed to import editorial URL"
  );
}

export async function updateEditorial(
  articleId: string,
  input: UpdateEditorialInput
): Promise<EditorialArticleDetail> {
  return requestJson<EditorialArticleDetail>(
    `./api/editorials/${encodeURIComponent(articleId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(input),
    },
    "Failed to update editorial"
  );
}

export async function deleteEditorial(articleId: string): Promise<void> {
  const resp = await fetch(`./api/editorials/${encodeURIComponent(articleId)}`, {
    method: "DELETE",
    headers: { Accept: "application/json" },
  });
  if (!resp.ok) {
    throw new Error(await extractErrorMessage(resp, "Failed to delete editorial"));
  }
}

export async function listAnnotations(params?: ListAnnotationsParams): Promise<AnnotationListResponse> {
  const qs = buildQuery(params as Record<string, string | number | boolean | undefined | null>);
  return requestJson<AnnotationListResponse>(
    `./api/annotations${qs}`,
    undefined,
    "Failed to load annotations"
  );
}

export async function createAnnotation(
  input: CreateAnnotationInput
): Promise<EditorialAnnotation> {
  return requestJson<EditorialAnnotation>(
    "./api/annotations",
    {
      method: "POST",
      body: JSON.stringify(input),
    },
    "Failed to save annotation"
  );
}

export async function updateAnnotation(
  annotationId: string,
  input: UpdateAnnotationInput
): Promise<EditorialAnnotation> {
  return requestJson<EditorialAnnotation>(
    `./api/annotations/${encodeURIComponent(annotationId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(input),
    },
    "Failed to update annotation"
  );
}

export async function deleteAnnotation(annotationId: string): Promise<void> {
  const resp = await fetch(`./api/annotations/${encodeURIComponent(annotationId)}`, {
    method: "DELETE",
    headers: { Accept: "application/json" },
  });
  if (!resp.ok) {
    throw new Error(await extractErrorMessage(resp, "Failed to delete annotation"));
  }
}

export function buildExportMarkdownUrl(
  params?: Pick<ListAnnotationsParams, "theme" | "note_type" | "q">
): string {
  const qs = buildQuery({
    theme: params?.theme,
    note_type: params?.note_type,
    q: params?.q,
  });
  return `./api/annotations/export.md${qs}`;
}
