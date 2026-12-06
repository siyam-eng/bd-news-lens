import { getAuthHeaders, getAuthState, onAuthBoundary } from "./auth";
import {
  deriveEditorialMetrics,
  normalizeEditorialParagraph,
  reanchorAnnotationsLocally,
  splitIntoEditorialParagraphs,
} from "./editorialText";
import type {
  AnnotationListResponse,
  BcsThemeMeta,
  CreateAnnotationInput,
  CreateManualEditorialInput,
  EditorialAnnotation,
  EditorialArticleDetail,
  EditorialArticleSummary,
  EditorialListResponse,
  EditorialsMeta,
  ImportUrlInput,
  ImportUrlPreview,
  ListAnnotationsParams,
  ListEditorialsParams,
  NotebookAnnotationItem,
  UpdateAnnotationInput,
  UpdateEditorialInput,
} from "./editorialTypes";
import {
  createVisitorAnnotation,
  deleteVisitorAnnotation,
  getVisitorArticleAnnotations,
  getVisitorArticleStudyState,
  listVisitorNotebookAnnotations,
  renderNotebookMarkdownClient,
  setVisitorStudyState,
  triggerMarkdownDownload,
  updateVisitorAnnotation,
} from "./visitorStore";

export const META_TTL_MS = 30_000;
export const ARTICLE_CACHE_LIMIT = 40;
export const FEED_CACHE_LIMIT = 24;
export const NOTEBOOK_CACHE_LIMIT = 16;

export interface EditorialTransport {
  fetchMeta(): Promise<EditorialsMeta>;
  listEditorials(params?: ListEditorialsParams): Promise<EditorialListResponse>;
  getEditorial(articleId: string): Promise<EditorialArticleDetail>;
  refreshEditorials(): Promise<{ started: boolean; conflict?: boolean }>;
  triggerGrading(input?: {
    force_regrade?: boolean;
    max_articles?: number;
  }): Promise<{ started: boolean; conflict?: boolean }>;
  createManualEditorial(input: CreateManualEditorialInput): Promise<EditorialArticleDetail>;
  importEditorialUrl(input: ImportUrlInput & { save: true }): Promise<EditorialArticleDetail>;
  importEditorialUrl(input: ImportUrlInput & { save?: false }): Promise<ImportUrlPreview>;
  importEditorialUrl(input: ImportUrlInput): Promise<ImportUrlPreview | EditorialArticleDetail>;
  updateEditorial(articleId: string, input: UpdateEditorialInput): Promise<EditorialArticleDetail>;
  deleteEditorial(articleId: string): Promise<void>;
  listAnnotations(params?: ListAnnotationsParams): Promise<AnnotationListResponse>;
  createAnnotation(input: CreateAnnotationInput): Promise<EditorialAnnotation>;
  updateAnnotation(
    annotationId: string,
    input: UpdateAnnotationInput
  ): Promise<EditorialAnnotation>;
  deleteAnnotation(annotationId: string): Promise<void>;
  buildExportMarkdownUrl(
    params?: Pick<ListAnnotationsParams, "theme" | "note_type" | "q">
  ): string;
  exportNotebookMarkdown?(
    params?: Pick<ListAnnotationsParams, "theme" | "note_type" | "q">
  ): Promise<string>;
}

export interface SessionOptimisticState {
  readRevs: Map<string, number>;
  bookmarkRevs: Map<string, number>;
  themesRevs: Map<string, number>;
  pendingCreates: Map<string, Promise<EditorialAnnotation>>;
  tempToRealId: Map<string, string>;
  cancelledTempIds: Set<string>;
  pendingTempEdits: Map<string, UpdateAnnotationInput>;
  pendingDeletes: Set<string>;
  pendingSyncCount: number;
  justSynced: boolean;
}

export interface MutationResult<T = void> {
  ok: boolean;
  data?: T;
  error?: string;
  stale?: boolean;
}

export interface CreateAnnotationHandle {
  tempId: string;
  promise: Promise<MutationResult<EditorialAnnotation> & { tempId: string; cancelled?: boolean }>;
}

function buildQuery(
  params?: Record<string, string | number | boolean | undefined | null>
): string {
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

export function createHttpEditorialTransport(
  fetchImpl: typeof fetch = (...args) => globalThis.fetch(...args)
): EditorialTransport {
  async function requestJson<T>(
    url: string,
    init?: RequestInit,
    fallback = "Request failed"
  ): Promise<T> {
    const authHeaders = await getAuthHeaders({
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
    });
    const resp = await fetchImpl(url, {
      ...init,
      headers: {
        ...authHeaders,
        ...init?.headers,
      },
    });
    if (!resp.ok) {
      throw new Error(await extractErrorMessage(resp, fallback));
    }
    return (await resp.json()) as T;
  }

  function importEditorialUrl(
    input: ImportUrlInput & { save: true }
  ): Promise<EditorialArticleDetail>;
  function importEditorialUrl(
    input: ImportUrlInput & { save?: false }
  ): Promise<ImportUrlPreview>;
  function importEditorialUrl(
    input: ImportUrlInput
  ): Promise<ImportUrlPreview | EditorialArticleDetail>;
  function importEditorialUrl(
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

  return {
    fetchMeta() {
      return requestJson<EditorialsMeta>(
        "./api/editorials/meta",
        undefined,
        "Failed to load editorials metadata"
      );
    },

    listEditorials(params?: ListEditorialsParams) {
      const qs = buildQuery(
        params as Record<string, string | number | boolean | undefined | null>
      );
      return requestJson<EditorialListResponse>(
        `./api/editorials${qs}`,
        undefined,
        "Failed to load editorials"
      );
    },

    getEditorial(articleId: string) {
      return requestJson<EditorialArticleDetail>(
        `./api/editorials/${encodeURIComponent(articleId)}`,
        undefined,
        "Failed to load editorial"
      );
    },

    async refreshEditorials() {
      const resp = await fetchImpl("./api/editorials/refresh", {
        method: "POST",
        headers: await getAuthHeaders({ Accept: "application/json" }),
      });
      if (resp.status === 409) {
        return { started: false, conflict: true };
      }
      if (!resp.ok) {
        throw new Error(await extractErrorMessage(resp, "Editorial refresh failed"));
      }
      return { started: true };
    },

    async triggerGrading(input?: { force_regrade?: boolean; max_articles?: number }) {
      const resp = await fetchImpl("./api/editorials/grade", {
        method: "POST",
        headers: await getAuthHeaders({
          Accept: "application/json",
          "Content-Type": "application/json",
        }),
        body: JSON.stringify(input ?? {}),
      });
      if (resp.status === 409) {
        return { started: false, conflict: true };
      }
      if (!resp.ok) {
        throw new Error(await extractErrorMessage(resp, "Editorial grading failed"));
      }
      return { started: true };
    },

    createManualEditorial(input: CreateManualEditorialInput) {
      return requestJson<EditorialArticleDetail>(
        "./api/editorials/manual",
        {
          method: "POST",
          body: JSON.stringify(input),
        },
        "Failed to save editorial"
      );
    },

    importEditorialUrl,

    updateEditorial(articleId: string, input: UpdateEditorialInput) {
      return requestJson<EditorialArticleDetail>(
        `./api/editorials/${encodeURIComponent(articleId)}`,
        {
          method: "PATCH",
          body: JSON.stringify(input),
        },
        "Failed to update editorial"
      );
    },

    async deleteEditorial(articleId: string) {
      const resp = await fetchImpl(`./api/editorials/${encodeURIComponent(articleId)}`, {
        method: "DELETE",
        headers: await getAuthHeaders({ Accept: "application/json" }),
      });
      if (!resp.ok) {
        throw new Error(await extractErrorMessage(resp, "Failed to delete editorial"));
      }
    },

    listAnnotations(params?: ListAnnotationsParams) {
      const qs = buildQuery(
        params as Record<string, string | number | boolean | undefined | null>
      );
      return requestJson<AnnotationListResponse>(
        `./api/annotations${qs}`,
        undefined,
        "Failed to load annotations"
      );
    },

    createAnnotation(input: CreateAnnotationInput) {
      return requestJson<EditorialAnnotation>(
        "./api/annotations",
        {
          method: "POST",
          body: JSON.stringify(input),
        },
        "Failed to save annotation"
      );
    },

    updateAnnotation(annotationId: string, input: UpdateAnnotationInput) {
      return requestJson<EditorialAnnotation>(
        `./api/annotations/${encodeURIComponent(annotationId)}`,
        {
          method: "PATCH",
          body: JSON.stringify(input),
        },
        "Failed to update annotation"
      );
    },

    async deleteAnnotation(annotationId: string) {
      const resp = await fetchImpl(`./api/annotations/${encodeURIComponent(annotationId)}`, {
        method: "DELETE",
        headers: await getAuthHeaders({ Accept: "application/json" }),
      });
      if (!resp.ok) {
        throw new Error(await extractErrorMessage(resp, "Failed to delete annotation"));
      }
    },

    buildExportMarkdownUrl(params?: Pick<ListAnnotationsParams, "theme" | "note_type" | "q">) {
      const qs = buildQuery({
        theme: params?.theme,
        note_type: params?.note_type,
        q: params?.q,
      });
      return `./api/annotations/export.md${qs}`;
    },

    async exportNotebookMarkdown(
      params?: Pick<ListAnnotationsParams, "theme" | "note_type" | "q">
    ) {
      const qs = buildQuery({
        theme: params?.theme,
        note_type: params?.note_type,
        q: params?.q,
      });
      const resp = await fetchImpl(`./api/annotations/export.md${qs}`, {
        headers: await getAuthHeaders({ Accept: "text/markdown, text/plain" }),
      });
      if (!resp.ok) {
        throw new Error(await extractErrorMessage(resp, "Failed to export notebook"));
      }
      return resp.text();
    },
  };
}

export type EditorialTransportOp = keyof Omit<EditorialTransport, "buildExportMarkdownUrl">;

export interface DeferredTransportCall<T = unknown> {
  readonly settled: boolean;
  waitUntilCalled(): Promise<void>;
  resolve(value: T): void;
  resolveDefault(): void;
  reject(reason?: unknown): void;
}

export interface InMemoryEditorialTransportOptions {
  meta?: EditorialsMeta;
  articles?: EditorialArticleDetail[];
  previews?: Record<string, ImportUrlPreview>;
}

export interface InMemoryEditorialTransport extends EditorialTransport {
  readonly calls: Array<{ op: EditorialTransportOp; args: unknown[] }>;
  getCalls(op?: EditorialTransportOp): Array<{ op: EditorialTransportOp; args: unknown[] }>;
  clearCalls(): void;
  deferNext<T = unknown>(op: EditorialTransportOp): DeferredTransportCall<T>;
  failNext(op: EditorialTransportOp, error?: unknown): void;
  setConflictNext(op: "refreshEditorials" | "triggerGrading"): void;
  getArticlesSnapshot(): EditorialArticleDetail[];
  getMetaSnapshot(): EditorialsMeta;
  setMeta(patch: Partial<EditorialsMeta>): void;
}

function defaultInMemoryMeta(): EditorialsMeta {
  return {
    refreshing: false,
    last_run_at: null,
    last_error: null,
    grading: false,
    llm_grading_available: false,
    llm_graded_count: 0,
    total_articles_count: 0,
    last_grade_error: null,
    themes: [],
    sources: [],
  };
}

function cloneValue<T>(value: T): T {
  if (value === null || typeof value !== "object") return value;
  if (Array.isArray(value)) {
    return value.map((item) => cloneValue(item)) as unknown as T;
  }
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
    if (v !== undefined) {
      out[k] = cloneValue(v);
    }
  }
  return out as T;
}

function toSummary(detail: EditorialArticleDetail): EditorialArticleSummary {
  const { paragraphs: _p, annotations: _a, ...summary } = detail;
  return cloneValue(summary);
}

export function createInMemoryEditorialTransport(
  options: InMemoryEditorialTransportOptions = {}
): InMemoryEditorialTransport {
  let meta: EditorialsMeta = cloneValue(options.meta ?? defaultInMemoryMeta());
  let articles: EditorialArticleDetail[] = cloneValue(options.articles ?? []);
  const previews = new Map<string, ImportUrlPreview>(
    Object.entries(options.previews ?? {}).map(([url, preview]) => [url, cloneValue(preview)])
  );

  let manualSeq = 1;
  let annSeq = 1;
  let timeSeq = 1;

  const nextIso = () => {
    const secs = String(timeSeq++).padStart(2, "0");
    return `2026-12-04T10:00:${secs}Z`;
  };

  const calls: Array<{ op: EditorialTransportOp; args: unknown[] }> = [];
  const deferredQueues = new Map<
    EditorialTransportOp,
    Array<{
      setHandler: (runDefault: () => unknown) => Promise<unknown>;
    }>
  >();
  const failureQueues = new Map<EditorialTransportOp, unknown[]>();
  const conflictQueues = new Set<"refreshEditorials" | "triggerGrading">();

  function runWithControls<T>(
    op: EditorialTransportOp,
    args: unknown[],
    execute: () => T
  ): Promise<T> {
    calls.push({ op, args: cloneValue(args) });

    if (
      (op === "refreshEditorials" || op === "triggerGrading") &&
      conflictQueues.has(op)
    ) {
      conflictQueues.delete(op);
      return Promise.resolve({ started: false, conflict: true } as unknown as T);
    }

    const failures = failureQueues.get(op);
    if (failures && failures.length > 0) {
      const err = failures.shift();
      return Promise.reject(err instanceof Error ? err : new Error(String(err ?? "Request failed")));
    }

    const deferredQueue = deferredQueues.get(op);
    if (deferredQueue && deferredQueue.length > 0) {
      const entry = deferredQueue.shift()!;
      return entry.setHandler(execute) as Promise<T>;
    }

    try {
      return Promise.resolve(execute());
    } catch (err) {
      return Promise.reject(err);
    }
  }

  function importEditorialUrl(
    input: ImportUrlInput & { save: true }
  ): Promise<EditorialArticleDetail>;
  function importEditorialUrl(
    input: ImportUrlInput & { save?: false }
  ): Promise<ImportUrlPreview>;
  function importEditorialUrl(
    input: ImportUrlInput
  ): Promise<ImportUrlPreview | EditorialArticleDetail>;
  function importEditorialUrl(
    input: ImportUrlInput
  ): Promise<ImportUrlPreview | EditorialArticleDetail> {
    return runWithControls("importEditorialUrl", [input], () => {
      const existingByUrl = articles.find((a) => a.url === input.url);
      const preview = previews.get(input.url);
      if (!input.save) {
        if (!preview) {
          throw new Error(`No preview configured for URL: ${input.url}`);
        }
        return cloneValue(preview);
      }
      if (existingByUrl) {
        return cloneValue(existingByUrl);
      }
      if (!preview) {
        throw new Error(`No preview configured for URL: ${input.url}`);
      }
      const now = nextIso();
      const created: EditorialArticleDetail = {
        id: `imported_${manualSeq++}`,
        source_id: "manual",
        source_name: input.source_name ?? preview.source_name,
        scope: input.scope ?? preview.scope,
        language: preview.language,
        url: preview.url,
        title: preview.title,
        author: preview.author,
        published_at: preview.published_at,
        fetched_at: now,
        word_count: preview.word_count,
        reading_time_min: preview.reading_time_min,
        summary: preview.summary,
        themes: cloneValue(input.themes ?? preview.themes),
        is_manual: true,
        is_read: false,
        is_bookmarked: false,
        annotation_count: 0,
        paragraphs: cloneValue(preview.paragraphs),
        annotations: [],
      };
      articles = [created, ...articles];
      meta.total_articles_count = articles.length;
      return cloneValue(created);
    });
  }

  return {
    calls,

    getCalls(op?: EditorialTransportOp) {
      return op ? calls.filter((c) => c.op === op) : [...calls];
    },

    clearCalls() {
      calls.length = 0;
    },

    deferNext<T = unknown>(op: EditorialTransportOp): DeferredTransportCall<T> {
      let called = false;
      let settled = false;
      let resolveWaiter: (() => void) | null = null;
      const calledPromise = new Promise<void>((res) => {
        resolveWaiter = res;
      });

      let outerResolve!: (val: T) => void;
      let outerReject!: (reason?: unknown) => void;
      let defaultExec: (() => unknown) | null = null;

      const queue = deferredQueues.get(op) ?? [];
      queue.push({
        setHandler(runDefault: () => unknown) {
          called = true;
          defaultExec = runDefault;
          resolveWaiter?.();
          return new Promise<T>((res, rej) => {
            outerResolve = res;
            outerReject = rej;
          });
        },
      });
      deferredQueues.set(op, queue);

      return {
        get settled() {
          return settled;
        },
        waitUntilCalled() {
          return called ? Promise.resolve() : calledPromise;
        },
        resolve(value: T) {
          if (settled) return;
          settled = true;
          outerResolve(cloneValue(value));
        },
        resolveDefault() {
          if (settled) return;
          settled = true;
          if (!defaultExec) {
            outerReject(new Error(`Deferred call for ${op} was never invoked`));
            return;
          }
          try {
            const result = defaultExec() as T;
            outerResolve(result);
          } catch (err) {
            outerReject(err);
          }
        },
        reject(reason?: unknown) {
          if (settled) return;
          settled = true;
          outerReject(reason instanceof Error ? reason : new Error(String(reason ?? "Request failed")));
        },
      };
    },

    failNext(op: EditorialTransportOp, error: unknown = new Error("Simulated transport error")) {
      const queue = failureQueues.get(op) ?? [];
      queue.push(error);
      failureQueues.set(op, queue);
    },

    setConflictNext(op: "refreshEditorials" | "triggerGrading") {
      conflictQueues.add(op);
    },

    getArticlesSnapshot() {
      return cloneValue(articles);
    },

    getMetaSnapshot() {
      return cloneValue(meta);
    },

    setMeta(patch: Partial<EditorialsMeta>) {
      meta = { ...meta, ...cloneValue(patch) };
    },

    fetchMeta() {
      return runWithControls("fetchMeta", [], () => cloneValue(meta));
    },

    listEditorials(params: ListEditorialsParams = {}) {
      return runWithControls("listEditorials", [params], () => {
        const qLower = params.q?.trim().toLowerCase() ?? "";
        const filtered = articles.filter((art) => {
          if (params.scope && art.scope !== params.scope) return false;
          if (params.source_id && art.source_id !== params.source_id) return false;
          if (params.theme && !art.themes.includes(params.theme)) return false;
          if (params.bookmarked !== undefined && art.is_bookmarked !== params.bookmarked) {
            return false;
          }
          if (params.unread === true && art.is_read) return false;
          if (params.unread === false && !art.is_read) return false;
          if (params.priority && art.grade?.priority_tier !== params.priority) return false;
          if (params.author_type && art.grade?.author_type !== params.author_type) return false;
          if (params.analytical_mode && art.grade?.analytical_mode !== params.analytical_mode) {
            return false;
          }
          if (
            params.bcs_paper &&
            !(art.grade?.bcs_papers ?? []).includes(params.bcs_paper)
          ) {
            return false;
          }
          if (
            params.min_score !== undefined &&
            (art.grade?.total_score ?? 0) < params.min_score
          ) {
            return false;
          }
          if (qLower) {
            const haystack = [
              art.title,
              art.summary,
              art.source_name,
              art.author ?? "",
              art.grade?.verdict ?? "",
            ]
              .join(" ")
              .toLowerCase();
            if (!haystack.includes(qLower)) return false;
          }
          return true;
        });

        const sort = params.sort ?? "score";
        const sorted = [...filtered].sort((a, b) => {
          if (sort === "newest") {
            return b.published_at.localeCompare(a.published_at);
          }
          if (sort === "bd_relevance") {
            return (
              (b.grade?.bd_relevance ?? 0) - (a.grade?.bd_relevance ?? 0) ||
              b.published_at.localeCompare(a.published_at)
            );
          }
          if (sort === "global_influence") {
            return (
              (b.grade?.global_influence ?? 0) - (a.grade?.global_influence ?? 0) ||
              b.published_at.localeCompare(a.published_at)
            );
          }
          if (sort === "analytical_depth") {
            return (
              (b.grade?.analytical_depth_score ?? 0) -
                (a.grade?.analytical_depth_score ?? 0) ||
              b.published_at.localeCompare(a.published_at)
            );
          }
          return (
            (b.grade?.total_score ?? 0) - (a.grade?.total_score ?? 0) ||
            b.published_at.localeCompare(a.published_at)
          );
        });

        const offset = Math.max(0, params.offset ?? 0);
        const limit = params.limit !== undefined ? Math.max(0, params.limit) : sorted.length;
        const page = sorted.slice(offset, offset + limit).map(toSummary);
        return {
          total: sorted.length,
          articles: page,
        };
      });
    },

    getEditorial(articleId: string) {
      return runWithControls("getEditorial", [articleId], () => {
        const found = articles.find((a) => a.id === articleId);
        if (!found) {
          throw new Error("Editorial not found (404)");
        }
        return cloneValue(found);
      });
    },

    refreshEditorials() {
      return runWithControls("refreshEditorials", [], () => ({ started: true }));
    },

    triggerGrading(input?: { force_regrade?: boolean; max_articles?: number }) {
      return runWithControls("triggerGrading", [input ?? {}], () => {
        meta.llm_graded_count = articles.length;
        meta.total_articles_count = articles.length;
        articles = articles.map((a) =>
          a.grade
            ? {
                ...a,
                grade: {
                  ...a.grade,
                  grading_source: "llm",
                  grading_model: "gemini-4-neon",
                },
              }
            : a
        );
        return { started: true };
      });
    },

    createManualEditorial(input: CreateManualEditorialInput) {
      return runWithControls("createManualEditorial", [input], () => {
        const paragraphs = splitIntoEditorialParagraphs(input.body_text);
        if (paragraphs.length === 0) {
          throw new Error("Body text cannot be empty (422)");
        }
        const { wordCount, readingTimeMin, summary } = deriveEditorialMetrics(paragraphs);
        const now = nextIso();
        const created: EditorialArticleDetail = {
          id: `manual_${manualSeq++}`,
          source_id: "manual",
          source_name: input.source_name,
          scope: input.scope,
          language: input.language ?? "en",
          url: input.url ?? null,
          title: normalizeEditorialParagraph(input.title),
          author: input.author ?? null,
          published_at: input.published_at ?? now,
          fetched_at: now,
          word_count: wordCount,
          reading_time_min: readingTimeMin,
          summary,
          themes: cloneValue(input.themes ?? []),
          is_manual: true,
          is_read: false,
          is_bookmarked: false,
          annotation_count: 0,
          paragraphs,
          annotations: [],
        };
        articles = [created, ...articles];
        meta.total_articles_count = articles.length;
        return cloneValue(created);
      });
    },

    importEditorialUrl,

    updateEditorial(articleId: string, input: UpdateEditorialInput) {
      return runWithControls("updateEditorial", [articleId, input], () => {
        const idx = articles.findIndex((a) => a.id === articleId);
        if (idx === -1) {
          throw new Error("Editorial not found (404)");
        }
        const current = articles[idx];
        let nextParagraphs = current.paragraphs;
        let nextWordCount = current.word_count;
        let nextReadingTime = current.reading_time_min;
        let nextSummary = current.summary;
        let nextAnnotations = current.annotations;

        if (typeof input.body_markdown === "string") {
          const split = splitIntoEditorialParagraphs(input.body_markdown);
          if (split.length === 0) {
            throw new Error("Editorial body cannot be empty (422)");
          }
          nextParagraphs = split;
          const metrics = deriveEditorialMetrics(split);
          nextWordCount = metrics.wordCount;
          nextReadingTime = metrics.readingTimeMin;
          nextSummary = metrics.summary;
          nextAnnotations = reanchorAnnotationsLocally(current.annotations, split);
        }

        const updated: EditorialArticleDetail = {
          ...current,
          title:
            input.title !== undefined
              ? normalizeEditorialParagraph(input.title)
              : current.title,
          is_read: input.is_read !== undefined ? input.is_read : current.is_read,
          is_bookmarked:
            input.is_bookmarked !== undefined ? input.is_bookmarked : current.is_bookmarked,
          themes: input.themes !== undefined ? cloneValue(input.themes) : current.themes,
          paragraphs: nextParagraphs,
          word_count: nextWordCount,
          reading_time_min: nextReadingTime,
          summary: nextSummary,
          annotations: nextAnnotations,
          annotation_count: nextAnnotations.length,
        };
        articles[idx] = updated;
        return cloneValue(updated);
      });
    },

    deleteEditorial(articleId: string) {
      return runWithControls("deleteEditorial", [articleId], () => {
        const before = articles.length;
        articles = articles.filter((a) => a.id !== articleId);
        if (articles.length === before) {
          throw new Error("Editorial not found (404)");
        }
        meta.total_articles_count = articles.length;
      });
    },

    listAnnotations(params: ListAnnotationsParams = {}) {
      return runWithControls("listAnnotations", [params], () => {
        const qLower = params.q?.trim().toLowerCase() ?? "";
        const items: NotebookAnnotationItem[] = [];
        for (const art of articles) {
          if (params.article_id && art.id !== params.article_id) continue;
          for (const ann of art.annotations) {
            if (params.theme && ann.theme_id !== params.theme) continue;
            if (params.note_type && ann.note_type !== params.note_type) continue;
            if (
              qLower &&
              !ann.quote_text.toLowerCase().includes(qLower) &&
              !ann.note_body.toLowerCase().includes(qLower) &&
              !art.title.toLowerCase().includes(qLower)
            ) {
              continue;
            }
            items.push({
              ...cloneValue(ann),
              article_title: art.title,
              source_name: art.source_name,
              scope: art.scope,
              published_at: art.published_at,
              article_url: art.url,
            });
          }
        }
        return {
          total: items.length,
          annotations: items,
        };
      });
    },

    createAnnotation(input: CreateAnnotationInput) {
      return runWithControls("createAnnotation", [input], () => {
        const art = articles.find((a) => a.id === input.article_id);
        if (!art) {
          throw new Error("Editorial not found (404)");
        }
        const now = nextIso();
        const created: EditorialAnnotation = {
          id: `ann_mem_${annSeq++}`,
          article_id: input.article_id,
          paragraph_index: input.paragraph_index,
          start_offset: input.start_offset,
          end_offset: input.end_offset,
          quote_text: input.quote_text,
          note_type: input.note_type,
          theme_id: input.theme_id ?? null,
          note_body: input.note_body ?? "",
          created_at: now,
          updated_at: now,
        };
        art.annotations = [...art.annotations, created];
        art.annotation_count = art.annotations.length;
        return cloneValue(created);
      });
    },

    updateAnnotation(annotationId: string, input: UpdateAnnotationInput) {
      return runWithControls("updateAnnotation", [annotationId, input], () => {
        for (const art of articles) {
          const idx = art.annotations.findIndex((a) => a.id === annotationId);
          if (idx === -1) continue;
          const prev = art.annotations[idx];
          const updated: EditorialAnnotation = {
            ...prev,
            note_type: input.note_type ?? prev.note_type,
            theme_id: input.theme_id !== undefined ? input.theme_id : prev.theme_id,
            note_body: input.note_body ?? prev.note_body,
            updated_at: nextIso(),
          };
          art.annotations[idx] = updated;
          return cloneValue(updated);
        }
        throw new Error("Annotation not found (404)");
      });
    },

    deleteAnnotation(annotationId: string) {
      return runWithControls("deleteAnnotation", [annotationId], () => {
        for (const art of articles) {
          const idx = art.annotations.findIndex((a) => a.id === annotationId);
          if (idx === -1) continue;
          art.annotations = art.annotations.filter((a) => a.id !== annotationId);
          art.annotation_count = art.annotations.length;
          return;
        }
        throw new Error("Annotation not found (404)");
      });
    },

    buildExportMarkdownUrl(params?: Pick<ListAnnotationsParams, "theme" | "note_type" | "q">) {
      const qs = buildQuery({
        theme: params?.theme,
        note_type: params?.note_type,
        q: params?.q,
      });
      return `./api/annotations/export.md${qs}`;
    },
  };
}

function touchLru<K, V>(cache: Map<K, V>, key: K, value: V, limit: number): void {
  if (cache.has(key)) {
    cache.delete(key);
  }
  cache.set(key, value);
  while (cache.size > limit) {
    const oldest = cache.keys().next().value;
    if (oldest === undefined) break;
    cache.delete(oldest);
  }
}

export interface FeedCacheKeyFields {
  scope: string;
  theme: string;
  sourceId: string;
  statusFilter: string;
  priority: string;
  authorType: string;
  analyticalMode: string;
  bcsPaper: string;
  sort: string;
  q: string;
}

export interface NotebookCacheKeyFields {
  theme: string;
  noteType: string;
  q: string;
}

export interface EditorialSession {
  getTransport(): EditorialTransport;
  setTransport(transport: EditorialTransport): void;
  subscribe(listener: () => void): () => void;

  getCachedMeta(): EditorialsMeta | null;
  setCachedMeta(meta: EditorialsMeta): void;
  fetchMeta(force?: boolean): Promise<EditorialsMeta>;

  getCachedArticle(id: string): EditorialArticleDetail | null;
  getCachedArticleSummary(id: string): EditorialArticleSummary | null;
  setCachedArticle(detail: EditorialArticleDetail): void;
  removeCachedArticle(id: string): void;
  removeCachedArticleEverywhere(id: string): void;
  getArticle(id: string): Promise<EditorialArticleDetail>;
  prefetchArticle(id: string): void;

  buildFeedCacheKey(fields: FeedCacheKeyFields): string;
  getCachedFeed(key: string): EditorialListResponse | null;
  setCachedFeed(key: string, resp: EditorialListResponse): void;
  loadFeed(
    params: ListEditorialsParams,
    cacheKey: string,
    options?: { appendTo?: EditorialArticleSummary[] }
  ): Promise<EditorialListResponse>;
  invalidateFeedCaches(): void;
  patchCachedArticleSummary(id: string, patch: Partial<EditorialArticleSummary>): void;

  buildNotebookCacheKey(fields: NotebookCacheKeyFields): string;
  getCachedNotebook(key: string): NotebookAnnotationItem[] | null;
  setCachedNotebook(key: string, items: NotebookAnnotationItem[]): void;
  loadNotebook(params: ListAnnotationsParams, cacheKey: string): Promise<NotebookAnnotationItem[]>;
  invalidateNotebookCaches(): void;
  buildExportMarkdownUrl(
    params?: Pick<ListAnnotationsParams, "theme" | "note_type" | "q">
  ): string;
  exportNotebookMarkdown(
    params: ListAnnotationsParams | undefined,
    themes: BcsThemeMeta[]
  ): Promise<void>;

  refreshEditorials(): Promise<{ started: boolean; conflict?: boolean }>;
  triggerGrading(input?: {
    force_regrade?: boolean;
    max_articles?: number;
  }): Promise<{ started: boolean; conflict?: boolean }>;
  createManualEditorial(input: CreateManualEditorialInput): Promise<EditorialArticleDetail>;
  importEditorialUrl(input: ImportUrlInput & { save: true }): Promise<EditorialArticleDetail>;
  importEditorialUrl(input: ImportUrlInput & { save?: false }): Promise<ImportUrlPreview>;
  importEditorialUrl(input: ImportUrlInput): Promise<ImportUrlPreview | EditorialArticleDetail>;
  deleteEditorial(articleId: string): Promise<void>;

  toggleRead(articleId: string): Promise<MutationResult<EditorialArticleDetail>>;
  toggleBookmark(
    articleId: string,
    fallbackSummary?: EditorialArticleSummary
  ): Promise<MutationResult<EditorialArticleDetail>>;
  toggleArticleTheme(
    articleId: string,
    themeId: string
  ): Promise<MutationResult<EditorialArticleDetail>>;
  saveEditorialMarkdown(
    articleId: string,
    input: { title: string; body_markdown: string }
  ): Promise<MutationResult<EditorialArticleDetail>>;

  createAnnotation(input: CreateAnnotationInput): CreateAnnotationHandle;
  updateAnnotation(
    articleId: string,
    annotationId: string,
    input: UpdateAnnotationInput
  ): Promise<MutationResult<EditorialAnnotation>>;
  deleteAnnotation(articleId: string, annotationId: string): Promise<MutationResult<void>>;
  updateNotebookAnnotation(
    annotationId: string,
    input: UpdateAnnotationInput,
    cacheKey: string,
    fallbackItems?: NotebookAnnotationItem[]
  ): Promise<MutationResult<EditorialAnnotation>>;
  deleteNotebookAnnotation(
    annotationId: string,
    cacheKey: string,
    fallbackItems?: NotebookAnnotationItem[]
  ): Promise<MutationResult<void>>;

  resolveAnnotationId(id: string): string;
  getSyncState(): { pendingSyncCount: number; justSynced: boolean };
  hasPendingMutations(articleId?: string): boolean;
  clearCaches(options?: { keepListeners?: boolean }): void;
}

export function createEditorialSession(
  initialTransport: EditorialTransport = createHttpEditorialTransport()
): EditorialSession {
  let transport: EditorialTransport = initialTransport;

  let cachedMeta: EditorialsMeta | null = null;
  let cachedMetaAt = 0;
  let inFlightMeta: Promise<EditorialsMeta> | null = null;

  function isVisitorLocalMode(): boolean {
    const auth = getAuthState();
    return auth.ready && !auth.isAuthenticated;
  }

  function overlayVisitorSummary(summary: EditorialArticleSummary): EditorialArticleSummary {
    const localState = getVisitorArticleStudyState(summary.id);
    const localAnnCount = getVisitorArticleAnnotations(summary.id).length;
    return {
      ...summary,
      is_read: localState?.is_read ?? false,
      is_bookmarked: localState?.is_bookmarked ?? false,
      annotation_count: localAnnCount,
    };
  }

  function overlayVisitorDetail(detail: EditorialArticleDetail): EditorialArticleDetail {
    const localState = getVisitorArticleStudyState(detail.id);
    const localAnns = getVisitorArticleAnnotations(detail.id);
    return {
      ...detail,
      is_read: localState?.is_read ?? false,
      is_bookmarked: localState?.is_bookmarked ?? false,
      annotations: localAnns,
      annotation_count: localAnns.length,
    };
  }

  const articleCache = new Map<string, EditorialArticleDetail>();
  const inFlightArticles = new Map<string, Promise<EditorialArticleDetail>>();
  const feedCache = new Map<string, EditorialListResponse>();
  const notebookCache = new Map<string, NotebookAnnotationItem[]>();

  const optimistic: SessionOptimisticState = {
    readRevs: new Map<string, number>(),
    bookmarkRevs: new Map<string, number>(),
    themesRevs: new Map<string, number>(),
    pendingCreates: new Map<string, Promise<EditorialAnnotation>>(),
    tempToRealId: new Map<string, string>(),
    cancelledTempIds: new Set<string>(),
    pendingTempEdits: new Map<string, UpdateAnnotationInput>(),
    pendingDeletes: new Set<string>(),
    pendingSyncCount: 0,
    justSynced: false,
  };

  const articleMutationEpoch = new Map<string, number>();
  const inFlightArticleMutations = new Map<string, number>();
  const tempIdToArticleId = new Map<string, string>();
  const pendingTempEditWaiters = new Map<
    string,
    Array<(res: MutationResult<EditorialAnnotation>) => void>
  >();
  const pendingDeleteCounts = new Map<string, number>();
  const activeSaveDeletedIds = new Map<number, { articleId: string; ids: Set<string> }>();
  const activeNotebookLoads = new Map<
    number,
    { deletedIds: Set<string>; updatedAnnotations: Map<string, EditorialAnnotation> }
  >();
  const annotationUpdateRevs = new Map<string, number>();
  const pendingAnnotationUpdates = new Map<
    string,
    {
      rev: number;
      note_type: EditorialAnnotation["note_type"];
      theme_id: string | null;
      note_body: string;
      updated_at: string;
      base: {
        note_type: EditorialAnnotation["note_type"];
        theme_id: string | null;
        note_body: string;
        updated_at: string;
      };
    }
  >();
  const pendingArticleDeleteCounts = new Map<string, number>();
  const deletedArticleIds = new Set<string>();
  const pendingReadValues = new Map<string, { rev: number; isRead: boolean }>();

  let syncSavedTimer: ReturnType<typeof setTimeout> | null = null;
  let tempSeq = 1;
  let saveSeqCounter = 1;
  let notebookLoadSeqCounter = 1;
  const listeners = new Set<() => void>();

  function addPendingDelete(id: string): void {
    const next = (pendingDeleteCounts.get(id) ?? 0) + 1;
    pendingDeleteCounts.set(id, next);
    optimistic.pendingDeletes.add(id);
  }

  function removePendingDelete(id: string): void {
    const next = (pendingDeleteCounts.get(id) ?? 0) - 1;
    if (next <= 0) {
      pendingDeleteCounts.delete(id);
      optimistic.pendingDeletes.delete(id);
    } else {
      pendingDeleteCounts.set(id, next);
    }
  }

  function addPendingArticleDelete(articleId: string): void {
    pendingArticleDeleteCounts.set(articleId, (pendingArticleDeleteCounts.get(articleId) ?? 0) + 1);
  }

  function removePendingArticleDelete(articleId: string): void {
    const next = (pendingArticleDeleteCounts.get(articleId) ?? 0) - 1;
    if (next <= 0) {
      pendingArticleDeleteCounts.delete(articleId);
    } else {
      pendingArticleDeleteCounts.set(articleId, next);
    }
  }

  function hasPendingArticleDelete(articleId: string): boolean {
    return (pendingArticleDeleteCounts.get(articleId) ?? 0) > 0;
  }

  function recordDeletedDuringSave(articleId: string, annotationId: string): void {
    for (const entry of activeSaveDeletedIds.values()) {
      if (entry.articleId === articleId) {
        entry.ids.add(annotationId);
      }
    }
  }

  function recordDeletedDuringNotebookLoad(annotationId: string): void {
    for (const entry of activeNotebookLoads.values()) {
      entry.deletedIds.add(annotationId);
      entry.updatedAnnotations.delete(annotationId);
    }
  }

  function recordUpdatedDuringNotebookLoad(annotation: EditorialAnnotation): void {
    for (const entry of activeNotebookLoads.values()) {
      if (!entry.deletedIds.has(annotation.id)) {
        entry.updatedAnnotations.set(annotation.id, annotation);
      }
    }
  }

  function stripAnnotationFromNotebookCaches(annotationId: string): void {
    for (const [key, items] of notebookCache.entries()) {
      if (items.some((item) => item.id === annotationId)) {
        notebookCache.set(
          key,
          items.filter((item) => item.id !== annotationId)
        );
      }
    }
  }

  function emit(): void {
    for (const listener of [...listeners]) {
      listener();
    }
  }

  function clearSyncTimer(): void {
    if (syncSavedTimer !== null) {
      clearTimeout(syncSavedTimer);
      syncSavedTimer = null;
    }
  }

  function beginSync(): void {
    clearSyncTimer();
    optimistic.justSynced = false;
    optimistic.pendingSyncCount += 1;
    emit();
  }

  function endSync(): void {
    optimistic.pendingSyncCount = Math.max(0, optimistic.pendingSyncCount - 1);
    if (optimistic.pendingSyncCount === 0) {
      optimistic.justSynced = true;
      clearSyncTimer();
      syncSavedTimer = setTimeout(() => {
        syncSavedTimer = null;
        optimistic.justSynced = false;
        emit();
      }, 1500);
    }
    emit();
  }

  function bumpArticleEpoch(articleId: string): void {
    articleMutationEpoch.set(articleId, (articleMutationEpoch.get(articleId) ?? 0) + 1);
  }

  function beginArticleMutation(articleId: string): void {
    bumpArticleEpoch(articleId);
    inFlightArticleMutations.set(articleId, (inFlightArticleMutations.get(articleId) ?? 0) + 1);
  }

  function endArticleMutation(articleId: string): void {
    const next = Math.max(0, (inFlightArticleMutations.get(articleId) ?? 0) - 1);
    if (next === 0) {
      inFlightArticleMutations.delete(articleId);
    } else {
      inFlightArticleMutations.set(articleId, next);
    }
  }

  function hasPendingMutations(articleId?: string): boolean {
    if (articleId !== undefined) {
      if ((inFlightArticleMutations.get(articleId) ?? 0) > 0) return true;
      for (const artId of tempIdToArticleId.values()) {
        if (artId === articleId) return true;
      }
      return false;
    }
    return optimistic.pendingSyncCount > 0 || optimistic.pendingCreates.size > 0;
  }

  function findFeedSummary(articleId: string): EditorialArticleSummary | null {
    for (const entry of feedCache.values()) {
      const hit = entry.articles.find((a) => a.id === articleId);
      if (hit) return hit;
    }
    return null;
  }

  function snapshotFeedAnnotationCounts(articleId: string): Map<string, number> {
    const counts = new Map<string, number>();
    for (const [key, entry] of feedCache.entries()) {
      const hit = entry.articles.find((a) => a.id === articleId);
      if (hit) {
        counts.set(key, hit.annotation_count);
      }
    }
    return counts;
  }

  function restoreFeedAnnotationCounts(
    articleId: string,
    counts: Map<string, number>
  ): void {
    for (const [key, prevCount] of counts.entries()) {
      const entry = feedCache.get(key);
      if (!entry) continue;
      let changed = false;
      const nextArticles = entry.articles.map((art) => {
        if (art.id !== articleId) return art;
        changed = true;
        return { ...art, annotation_count: prevCount };
      });
      if (changed) {
        feedCache.set(key, { ...entry, articles: nextArticles });
      }
    }
  }

  function patchCachedArticleSummaryInternal(
    id: string,
    patch: Partial<EditorialArticleSummary>
  ): void {
    const cachedDetail = articleCache.get(id);
    if (cachedDetail) {
      articleCache.set(id, { ...cachedDetail, ...patch });
    }
    for (const [key, entry] of feedCache.entries()) {
      let changed = false;
      const nextArticles = entry.articles.map((art) => {
        if (art.id !== id) return art;
        changed = true;
        return { ...art, ...patch };
      });
      if (changed) {
        feedCache.set(key, { ...entry, articles: nextArticles });
      }
    }
  }

  function setCachedArticleInternal(detail: EditorialArticleDetail): void {
    touchLru(articleCache, detail.id, detail, ARTICLE_CACHE_LIMIT);
  }

  function getCachedMeta(): EditorialsMeta | null {
    return cachedMeta;
  }

  function setCachedMeta(meta: EditorialsMeta): void {
    cachedMeta = meta;
    cachedMetaAt = Date.now();
    emit();
  }

  async function fetchMeta(force = false): Promise<EditorialsMeta> {
    const now = Date.now();
    if (
      !force &&
      cachedMeta &&
      !cachedMeta.refreshing &&
      !cachedMeta.grading &&
      now - cachedMetaAt < META_TTL_MS
    ) {
      return cachedMeta;
    }
    if (!force && inFlightMeta) {
      return inFlightMeta;
    }
    const req = transport
      .fetchMeta()
      .then((meta) => {
        setCachedMeta(meta);
        return meta;
      })
      .finally(() => {
        if (inFlightMeta === req) {
          inFlightMeta = null;
        }
      });
    inFlightMeta = req;
    return req;
  }

  function getCachedArticle(id: string): EditorialArticleDetail | null {
    const hit = articleCache.get(id) ?? null;
    if (hit) {
      articleCache.delete(id);
      articleCache.set(id, hit);
    }
    return hit;
  }

  function getCachedArticleSummary(id: string): EditorialArticleSummary | null {
    return articleCache.get(id) ?? findFeedSummary(id);
  }

  function setCachedArticle(detail: EditorialArticleDetail): void {
    setCachedArticleInternal(detail);
    emit();
  }

  function removeCachedArticle(id: string): void {
    articleCache.delete(id);
    inFlightArticles.delete(id);
    emit();
  }

  function removeCachedArticleEverywhere(id: string): void {
    bumpArticleEpoch(id);
    articleCache.delete(id);
    inFlightArticles.delete(id);
    for (const [key, entry] of feedCache.entries()) {
      const filtered = entry.articles.filter((art) => art.id !== id);
      if (filtered.length !== entry.articles.length) {
        feedCache.set(key, {
          total: Math.max(0, entry.total - (entry.articles.length - filtered.length)),
          articles: filtered,
        });
      }
    }
    emit();
  }

  function getArticle(id: string): Promise<EditorialArticleDetail> {
    if (deletedArticleIds.has(id)) {
      return Promise.reject(new Error("Editorial was deleted"));
    }
    const existing = inFlightArticles.get(id);
    if (existing) {
      return existing;
    }
    const startEpoch = articleMutationEpoch.get(id) ?? 0;
    const req = transport
      .getEditorial(id)
      .then((detail) => {
        if (deletedArticleIds.has(id)) {
          throw new Error("Editorial was deleted");
        }
        const effectiveDetail = isVisitorLocalMode() ? overlayVisitorDetail(detail) : detail;
        const currentEpoch = articleMutationEpoch.get(id) ?? 0;
        if (
          currentEpoch !== startEpoch ||
          hasPendingMutations(id) ||
          hasPendingArticleDelete(id)
        ) {
          const cached = articleCache.get(id);
          if (cached) {
            return cached;
          }
          const summary = findFeedSummary(id);
          if (summary) {
            return {
              ...effectiveDetail,
              is_read: summary.is_read,
              is_bookmarked: summary.is_bookmarked,
              themes: summary.themes,
              annotation_count: summary.annotation_count,
            };
          }
          return effectiveDetail;
        }
        setCachedArticleInternal(effectiveDetail);
        emit();
        return effectiveDetail;
      })
      .finally(() => {
        if (inFlightArticles.get(id) === req) {
          inFlightArticles.delete(id);
        }
      });
    inFlightArticles.set(id, req);
    return req;
  }

  function prefetchArticle(id: string): void {
    if (
      !id ||
      articleCache.has(id) ||
      inFlightArticles.has(id) ||
      deletedArticleIds.has(id) ||
      hasPendingArticleDelete(id)
    ) {
      return;
    }
    void getArticle(id).catch(() => {
      // Silent background prefetch failure — explicit open surfaces real errors.
    });
  }

  function parseFeedCacheStatusFilter(key: string): string | null {
    try {
      const parsed = JSON.parse(key) as { statusFilter?: unknown };
      return typeof parsed?.statusFilter === "string" ? parsed.statusFilter : null;
    } catch {
      return null;
    }
  }

  function buildFeedCacheKey(fields: FeedCacheKeyFields): string {
    return JSON.stringify({
      scope: fields.scope,
      theme: fields.theme,
      sourceId: fields.sourceId,
      statusFilter: fields.statusFilter,
      priority: fields.priority,
      authorType: fields.authorType,
      analyticalMode: fields.analyticalMode,
      bcsPaper: fields.bcsPaper,
      sort: fields.sort,
      q: fields.q.trim(),
    });
  }

  function getCachedFeed(key: string): EditorialListResponse | null {
    const hit = feedCache.get(key) ?? null;
    if (hit) {
      feedCache.delete(key);
      feedCache.set(key, hit);
    }
    return hit;
  }

  function setCachedFeed(key: string, resp: EditorialListResponse): void {
    touchLru(feedCache, key, resp, FEED_CACHE_LIMIT);
    emit();
  }

  async function loadFeed(
    params: ListEditorialsParams,
    cacheKey: string,
    options?: { appendTo?: EditorialArticleSummary[] }
  ): Promise<EditorialListResponse> {
    if (isVisitorLocalMode()) {
      const hasLocalStatusFilter = params.unread !== undefined || params.bookmarked !== undefined;
      const fetchParams: ListEditorialsParams = hasLocalStatusFilter
        ? {
            ...params,
            unread: undefined,
            bookmarked: undefined,
            limit: Math.max(params.limit ?? 50, 200),
            offset: 0,
          }
        : params;
      const resp = await transport.listEditorials(fetchParams);
      const overlaid = resp.articles
        .filter((art) => !deletedArticleIds.has(art.id))
        .map((art) => overlayVisitorSummary(art));
      const filtered = overlaid.filter((art) => {
        if (params.unread === true && art.is_read) return false;
        if (params.unread === false && !art.is_read) return false;
        if (params.bookmarked === true && !art.is_bookmarked) return false;
        if (params.bookmarked === false && art.is_bookmarked) return false;
        return true;
      });
      const entry: EditorialListResponse = hasLocalStatusFilter
        ? {
            total: filtered.length,
            articles: filtered.slice(params.offset ?? 0, (params.offset ?? 0) + (params.limit ?? 50)),
          }
        : {
            total: Math.max(0, resp.total - (resp.articles.length - filtered.length)),
            articles: options?.appendTo
              ? [
                  ...options.appendTo.filter((art) => !deletedArticleIds.has(art.id)),
                  ...filtered,
                ]
              : filtered,
          };
      touchLru(feedCache, cacheKey, entry, FEED_CACHE_LIMIT);
      emit();
      return entry;
    }

    const resp = await transport.listEditorials(params);
    const nonDeleted = resp.articles.filter((art) => !deletedArticleIds.has(art.id));
    const reconciled = nonDeleted.map((art) => {
      const pending = pendingReadValues.get(art.id);
      return pending ? { ...art, is_read: pending.isRead } : art;
    });
    const statusFiltered =
      params.unread === true
        ? reconciled.filter((art) => !art.is_read)
        : params.unread === false
          ? reconciled.filter((art) => art.is_read)
          : reconciled;
    const removedCount = resp.articles.length - statusFiltered.length;
    const nextArticles = options?.appendTo
      ? [
          ...options.appendTo.filter((art) => !deletedArticleIds.has(art.id)),
          ...statusFiltered,
        ]
      : statusFiltered;
    const entry: EditorialListResponse = {
      total: Math.max(0, resp.total - removedCount),
      articles: nextArticles,
    };
    touchLru(feedCache, cacheKey, entry, FEED_CACHE_LIMIT);
    emit();
    return entry;
  }

  function invalidateFeedCaches(): void {
    feedCache.clear();
    emit();
  }

  function patchCachedArticleSummary(
    id: string,
    patch: Partial<EditorialArticleSummary>
  ): void {
    patchCachedArticleSummaryInternal(id, patch);
    emit();
  }

  function buildNotebookCacheKey(fields: NotebookCacheKeyFields): string {
    return JSON.stringify({
      theme: fields.theme,
      noteType: fields.noteType,
      q: fields.q.trim(),
    });
  }

  function getCachedNotebook(key: string): NotebookAnnotationItem[] | null {
    const hit = notebookCache.get(key) ?? null;
    if (hit) {
      notebookCache.delete(key);
      notebookCache.set(key, hit);
    }
    return hit;
  }

  function setCachedNotebook(key: string, items: NotebookAnnotationItem[]): void {
    touchLru(notebookCache, key, items, NOTEBOOK_CACHE_LIMIT);
    emit();
  }

  async function loadNotebook(
    params: ListAnnotationsParams,
    cacheKey: string
  ): Promise<NotebookAnnotationItem[]> {
    if (isVisitorLocalMode()) {
      const localItems = listVisitorNotebookAnnotations(params);
      touchLru(notebookCache, cacheKey, localItems, NOTEBOOK_CACHE_LIMIT);
      emit();
      return localItems;
    }

    const loadSeq = notebookLoadSeqCounter++;
    const loadState = {
      deletedIds: new Set<string>(),
      updatedAnnotations: new Map<string, EditorialAnnotation>(),
    };
    activeNotebookLoads.set(loadSeq, loadState);

    try {
      const resp = await transport.listAnnotations(params);
      const filtered = resp.annotations
        .filter(
          (item) =>
            !optimistic.pendingDeletes.has(item.id) &&
            !loadState.deletedIds.has(item.id) &&
            !deletedArticleIds.has(item.article_id)
        )
        .map((item) => {
          const pending = pendingAnnotationUpdates.get(item.id);
          if (pending) {
            return {
              ...item,
              note_type: pending.note_type,
              theme_id: pending.theme_id,
              note_body: pending.note_body,
              updated_at: pending.updated_at,
            };
          }
          const settledUpdate = loadState.updatedAnnotations.get(item.id);
          if (settledUpdate) {
            return {
              ...item,
              note_type: settledUpdate.note_type,
              theme_id: settledUpdate.theme_id,
              note_body: settledUpdate.note_body,
              updated_at: settledUpdate.updated_at,
            };
          }
          return item;
        });
      touchLru(notebookCache, cacheKey, filtered, NOTEBOOK_CACHE_LIMIT);
      emit();
      return filtered;
    } finally {
      activeNotebookLoads.delete(loadSeq);
    }
  }

  function invalidateNotebookCaches(): void {
    notebookCache.clear();
    emit();
  }

  function buildExportMarkdownUrl(
    params?: Pick<ListAnnotationsParams, "theme" | "note_type" | "q">
  ): string {
    return transport.buildExportMarkdownUrl(params);
  }

  async function exportNotebookMarkdown(
    params: ListAnnotationsParams | undefined,
    themes: BcsThemeMeta[]
  ): Promise<void> {
    if (isVisitorLocalMode()) {
      const items = listVisitorNotebookAnnotations(params);
      const md = renderNotebookMarkdownClient(items, themes);
      triggerMarkdownDownload(md);
      return;
    }
    const cleanParams = {
      theme: params?.theme && params.theme !== "untagged" ? params.theme : undefined,
      note_type: params?.note_type,
      q: params?.q,
    };
    if (transport.exportNotebookMarkdown) {
      const md = await transport.exportNotebookMarkdown(cleanParams);
      triggerMarkdownDownload(md);
      return;
    }
    const resp = await transport.listAnnotations(cleanParams);
    const md = renderNotebookMarkdownClient(resp.annotations, themes);
    triggerMarkdownDownload(md);
  }

  function refreshEditorials(): Promise<{ started: boolean; conflict?: boolean }> {
    return transport.refreshEditorials();
  }

  function triggerGrading(input?: {
    force_regrade?: boolean;
    max_articles?: number;
  }): Promise<{ started: boolean; conflict?: boolean }> {
    return transport.triggerGrading(input);
  }

  async function createManualEditorial(
    input: CreateManualEditorialInput
  ): Promise<EditorialArticleDetail> {
    const saved = await transport.createManualEditorial(input);
    deletedArticleIds.delete(saved.id);
    setCachedArticleInternal(saved);
    feedCache.clear();
    emit();
    return saved;
  }

  function importEditorialUrl(
    input: ImportUrlInput & { save: true }
  ): Promise<EditorialArticleDetail>;
  function importEditorialUrl(
    input: ImportUrlInput & { save?: false }
  ): Promise<ImportUrlPreview>;
  function importEditorialUrl(
    input: ImportUrlInput
  ): Promise<ImportUrlPreview | EditorialArticleDetail>;
  async function importEditorialUrl(
    input: ImportUrlInput
  ): Promise<ImportUrlPreview | EditorialArticleDetail> {
    const result = await transport.importEditorialUrl(input);
    if (input.save && "id" in result) {
      deletedArticleIds.delete(result.id);
      setCachedArticleInternal(result);
      feedCache.clear();
      emit();
    }
    return result;
  }

  async function deleteEditorial(articleId: string): Promise<void> {
    addPendingArticleDelete(articleId);
    try {
      await transport.deleteEditorial(articleId);
      deletedArticleIds.add(articleId);
      bumpArticleEpoch(articleId);
      articleCache.delete(articleId);
      inFlightArticles.delete(articleId);
      for (const [key, entry] of feedCache.entries()) {
        const filtered = entry.articles.filter((art) => art.id !== articleId);
        if (filtered.length !== entry.articles.length) {
          feedCache.set(key, {
            total: Math.max(0, entry.total - (entry.articles.length - filtered.length)),
            articles: filtered,
          });
        }
      }
      notebookCache.clear();
      emit();
    } finally {
      removePendingArticleDelete(articleId);
    }
  }

  async function toggleRead(
    articleId: string
  ): Promise<MutationResult<EditorialArticleDetail>> {
    if (deletedArticleIds.has(articleId) || hasPendingArticleDelete(articleId)) {
      return { ok: false, stale: true, error: "Editorial was deleted" };
    }
    const cached = articleCache.get(articleId);
    const summary = findFeedSummary(articleId);
    const prevRead = cached?.is_read ?? summary?.is_read;
    if (prevRead === undefined) {
      return { ok: false, error: "Editorial not loaded" };
    }
    const nextRead = !prevRead;
    const rev = (optimistic.readRevs.get(articleId) ?? 0) + 1;
    optimistic.readRevs.set(articleId, rev);

    if (isVisitorLocalMode()) {
      setVisitorStudyState(articleId, { is_read: nextRead });
      patchCachedArticleSummaryInternal(articleId, { is_read: nextRead });
      for (const [key, entry] of feedCache.entries()) {
        const statusFilter = parseFeedCacheStatusFilter(key);
        if (statusFilter === "unread" && nextRead) {
          const filtered = entry.articles.filter((art) => art.id !== articleId);
          feedCache.set(key, {
            total: Math.max(0, entry.total - (entry.articles.length - filtered.length)),
            articles: filtered,
          });
        } else if (statusFilter === "read" && !nextRead) {
          const filtered = entry.articles.filter((art) => art.id !== articleId);
          feedCache.set(key, {
            total: Math.max(0, entry.total - (entry.articles.length - filtered.length)),
            articles: filtered,
          });
        } else if (statusFilter === "unread" || statusFilter === "read") {
          feedCache.delete(key);
        }
      }
      optimistic.readRevs.delete(articleId);
      emit();
      return { ok: true, data: articleCache.get(articleId) };
    }

    const statusSnapshots = new Map<string, EditorialListResponse>();
    const touchedStatusKeys = new Set<string>();
    for (const [key, entry] of feedCache.entries()) {
      const statusFilter = parseFeedCacheStatusFilter(key);
      if (statusFilter === "unread" || statusFilter === "read") {
        statusSnapshots.set(key, {
          total: entry.total,
          articles: [...entry.articles],
        });
      }
    }

    pendingReadValues.set(articleId, { rev, isRead: nextRead });
    beginArticleMutation(articleId);
    patchCachedArticleSummaryInternal(articleId, { is_read: nextRead });

    for (const [key, entry] of feedCache.entries()) {
      const statusFilter = parseFeedCacheStatusFilter(key);
      if (statusFilter === "unread") {
        if (nextRead) {
          const filtered = entry.articles.filter((art) => art.id !== articleId);
          if (filtered.length !== entry.articles.length) {
            touchedStatusKeys.add(key);
            feedCache.set(key, {
              total: Math.max(0, entry.total - (entry.articles.length - filtered.length)),
              articles: filtered,
            });
          }
        } else {
          touchedStatusKeys.add(key);
          feedCache.delete(key);
        }
      } else if (statusFilter === "read") {
        if (!nextRead) {
          const filtered = entry.articles.filter((art) => art.id !== articleId);
          if (filtered.length !== entry.articles.length) {
            touchedStatusKeys.add(key);
            feedCache.set(key, {
              total: Math.max(0, entry.total - (entry.articles.length - filtered.length)),
              articles: filtered,
            });
          }
        } else {
          touchedStatusKeys.add(key);
          feedCache.delete(key);
        }
      }
    }

    beginSync();

    try {
      const updated = await transport.updateEditorial(articleId, { is_read: nextRead });
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      if (optimistic.readRevs.get(articleId) !== rev) {
        return { ok: true, stale: true, data: updated };
      }
      patchCachedArticleSummaryInternal(articleId, { is_read: updated.is_read });
      emit();
      return { ok: true, data: updated };
    } catch (err) {
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      const msg = err instanceof Error ? err.message : "Failed to update read status";
      if (optimistic.readRevs.get(articleId) !== rev) {
        return { ok: false, stale: true, error: msg };
      }
      patchCachedArticleSummaryInternal(articleId, { is_read: prevRead });
      for (const key of touchedStatusKeys) {
        const snapshot = statusSnapshots.get(key);
        if (snapshot) {
          feedCache.set(key, snapshot);
        }
      }
      emit();
      return { ok: false, stale: false, error: msg };
    } finally {
      if (pendingReadValues.get(articleId)?.rev === rev) {
        pendingReadValues.delete(articleId);
      }
      endArticleMutation(articleId);
      endSync();
    }
  }

  async function toggleBookmark(
    articleId: string,
    fallbackSummary?: EditorialArticleSummary
  ): Promise<MutationResult<EditorialArticleDetail>> {
    if (deletedArticleIds.has(articleId) || hasPendingArticleDelete(articleId)) {
      return { ok: false, stale: true, error: "Editorial was deleted" };
    }
    const cached = articleCache.get(articleId);
    const summary = findFeedSummary(articleId) ?? fallbackSummary ?? null;
    const prevBookmarked = cached?.is_bookmarked ?? summary?.is_bookmarked;
    if (prevBookmarked === undefined) {
      return { ok: false, error: "Editorial not loaded" };
    }
    const nextBookmarked = !prevBookmarked;
    if (isVisitorLocalMode()) {
      setVisitorStudyState(articleId, { is_bookmarked: nextBookmarked });
      patchCachedArticleSummaryInternal(articleId, { is_bookmarked: nextBookmarked });
      for (const [key, entry] of feedCache.entries()) {
        const statusFilter = parseFeedCacheStatusFilter(key);
        if (statusFilter === "bookmarked") {
          if (!nextBookmarked) {
            const filtered = entry.articles.filter((art) => art.id !== articleId);
            feedCache.set(key, {
              total: Math.max(0, entry.total - (entry.articles.length - filtered.length)),
              articles: filtered,
            });
          } else {
            feedCache.delete(key);
          }
        }
      }
      emit();
      return { ok: true, data: articleCache.get(articleId) };
    }

    const rev = (optimistic.bookmarkRevs.get(articleId) ?? 0) + 1;
    optimistic.bookmarkRevs.set(articleId, rev);

    beginArticleMutation(articleId);
    patchCachedArticleSummaryInternal(articleId, { is_bookmarked: nextBookmarked });
    beginSync();

    try {
      const updated = await transport.updateEditorial(articleId, {
        is_bookmarked: nextBookmarked,
      });
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      if (optimistic.bookmarkRevs.get(articleId) !== rev) {
        return { ok: true, stale: true, data: updated };
      }
      patchCachedArticleSummaryInternal(articleId, {
        is_bookmarked: updated.is_bookmarked,
      });
      emit();
      return { ok: true, data: updated };
    } catch (err) {
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      const msg = err instanceof Error ? err.message : "Failed to update bookmark";
      if (optimistic.bookmarkRevs.get(articleId) !== rev) {
        return { ok: false, stale: true, error: msg };
      }
      patchCachedArticleSummaryInternal(articleId, { is_bookmarked: prevBookmarked });
      emit();
      return { ok: false, stale: false, error: msg };
    } finally {
      endArticleMutation(articleId);
      endSync();
    }
  }

  async function toggleArticleTheme(
    articleId: string,
    themeId: string
  ): Promise<MutationResult<EditorialArticleDetail>> {
    if (deletedArticleIds.has(articleId) || hasPendingArticleDelete(articleId)) {
      return { ok: false, stale: true, error: "Editorial was deleted" };
    }
    const cached = articleCache.get(articleId);
    const summary = findFeedSummary(articleId);
    const prevThemes = cached?.themes ?? summary?.themes;
    if (!prevThemes) {
      return { ok: false, error: "Editorial not loaded" };
    }
    const nextThemes = prevThemes.includes(themeId)
      ? prevThemes.filter((t) => t !== themeId)
      : [...prevThemes, themeId];
    const rev = (optimistic.themesRevs.get(articleId) ?? 0) + 1;
    optimistic.themesRevs.set(articleId, rev);

    beginArticleMutation(articleId);
    patchCachedArticleSummaryInternal(articleId, { themes: nextThemes });
    beginSync();

    try {
      const updated = await transport.updateEditorial(articleId, { themes: nextThemes });
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      if (optimistic.themesRevs.get(articleId) !== rev) {
        return { ok: true, stale: true, data: updated };
      }
      patchCachedArticleSummaryInternal(articleId, { themes: updated.themes });
      emit();
      return { ok: true, data: updated };
    } catch (err) {
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      const msg = err instanceof Error ? err.message : "Failed to update themes";
      if (optimistic.themesRevs.get(articleId) !== rev) {
        return { ok: false, stale: true, error: msg };
      }
      patchCachedArticleSummaryInternal(articleId, { themes: prevThemes });
      emit();
      return { ok: false, stale: false, error: msg };
    } finally {
      endArticleMutation(articleId);
      endSync();
    }
  }

  async function saveEditorialMarkdown(
    articleId: string,
    input: { title: string; body_markdown: string }
  ): Promise<MutationResult<EditorialArticleDetail>> {
    if (deletedArticleIds.has(articleId) || hasPendingArticleDelete(articleId)) {
      return { ok: false, stale: true, error: "Editorial was deleted" };
    }
    const nextTitle = normalizeEditorialParagraph(input.title);
    const nextBody = input.body_markdown.trim();
    if (!nextTitle || !nextBody) {
      return { ok: false, error: "Title and body cannot be empty." };
    }

    const nextParagraphs = splitIntoEditorialParagraphs(nextBody);
    if (nextParagraphs.length === 0) {
      return { ok: false, error: "Body cannot be empty." };
    }

    const prevArticle = articleCache.get(articleId);
    if (!prevArticle) {
      return { ok: false, error: "Editorial not loaded" };
    }

    const { wordCount, readingTimeMin, summary: nextSummary } =
      deriveEditorialMetrics(nextParagraphs);
    const reanchoredAnns = reanchorAnnotationsLocally(prevArticle.annotations, nextParagraphs);

    const optimisticDetail: EditorialArticleDetail = {
      ...prevArticle,
      title: nextTitle,
      paragraphs: nextParagraphs,
      word_count: wordCount,
      reading_time_min: readingTimeMin,
      summary: nextSummary,
      annotations: reanchoredAnns,
      annotation_count: reanchoredAnns.length,
    };

    const saveSeq = saveSeqCounter++;
    const deletedDuringSave = new Set<string>();
    activeSaveDeletedIds.set(saveSeq, { articleId, ids: deletedDuringSave });

    beginArticleMutation(articleId);
    setCachedArticleInternal(optimisticDetail);
    patchCachedArticleSummaryInternal(articleId, {
      title: nextTitle,
      word_count: wordCount,
      reading_time_min: readingTimeMin,
      summary: nextSummary,
      annotation_count: reanchoredAnns.length,
    });
    notebookCache.clear();
    beginSync();

    const isSuppressedDelete = (id: string): boolean =>
      optimistic.pendingDeletes.has(id) ||
      optimistic.cancelledTempIds.has(id) ||
      deletedDuringSave.has(id);

    try {
      const updated = await transport.updateEditorial(articleId, {
        title: nextTitle,
        body_markdown: nextBody,
      });
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      const current = articleCache.get(articleId);
      const livePrevIds = new Set<string>();
      for (const p of prevArticle.annotations) {
        const resolvedId = optimistic.tempToRealId.get(p.id) ?? p.id;
        // Exclude non-promoted real IDs so server-side deletions are respected,
        // while keeping still-pending or newly-promoted temp creates eligible.
        if (resolvedId === p.id && !optimistic.pendingCreates.has(p.id)) {
          livePrevIds.add(p.id);
        }
      }
      const serverAnnotations = updated.annotations.filter((a) => !isSuppressedDelete(a.id));
      const extraAnns = current
        ? current.annotations.filter(
            (a) =>
              !livePrevIds.has(a.id) &&
              !isSuppressedDelete(a.id) &&
              !serverAnnotations.some((u) => u.id === a.id)
          )
        : [];
      const reanchoredExtra =
        extraAnns.length > 0
          ? reanchorAnnotationsLocally(extraAnns, updated.paragraphs)
          : [];
      const mergedAnns = [...serverAnnotations, ...reanchoredExtra];
      const finalDetail: EditorialArticleDetail = {
        ...updated,
        is_read: current ? current.is_read : updated.is_read,
        is_bookmarked: current ? current.is_bookmarked : updated.is_bookmarked,
        themes: current ? current.themes : updated.themes,
        annotations: mergedAnns,
        annotation_count: mergedAnns.length,
      };
      setCachedArticleInternal(finalDetail);
      patchCachedArticleSummaryInternal(articleId, {
        title: finalDetail.title,
        word_count: finalDetail.word_count,
        reading_time_min: finalDetail.reading_time_min,
        summary: finalDetail.summary,
        annotation_count: finalDetail.annotation_count,
      });
      notebookCache.clear();
      emit();
      return { ok: true, data: finalDetail };
    } catch (err) {
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      const current = articleCache.get(articleId);
      const currentById = new Map((current?.annotations ?? []).map((a) => [a.id, a]));
      const restoredIds = new Set<string>();
      const baseRestored: EditorialAnnotation[] = [];

      for (const p of prevArticle.annotations) {
        const resolvedId = optimistic.tempToRealId.get(p.id) ?? p.id;
        restoredIds.add(p.id);
        restoredIds.add(resolvedId);

        if (
          optimistic.cancelledTempIds.has(p.id) ||
          optimistic.cancelledTempIds.has(resolvedId) ||
          optimistic.pendingDeletes.has(resolvedId) ||
          deletedDuringSave.has(resolvedId)
        ) {
          continue;
        }

        const live = currentById.get(resolvedId);
        if (live) {
          baseRestored.push({
            ...live,
            paragraph_index: p.paragraph_index,
            start_offset: p.start_offset,
            end_offset: p.end_offset,
            quote_text: p.quote_text,
          });
        } else if (optimistic.pendingCreates.has(p.id)) {
          baseRestored.push(p);
        } else if (!current) {
          if (!p.id.startsWith("temp_")) {
            baseRestored.push(p);
          } else if (optimistic.tempToRealId.has(p.id)) {
            baseRestored.push({ ...p, id: resolvedId });
          }
        }
      }

      const extraAnns = current
        ? current.annotations.filter(
            (a) => !restoredIds.has(a.id) && !isSuppressedDelete(a.id)
          )
        : [];
      const reanchoredExtra =
        extraAnns.length > 0
          ? reanchorAnnotationsLocally(extraAnns, prevArticle.paragraphs)
          : [];
      const restoredAnns = [...baseRestored, ...reanchoredExtra];
      const restoredArticle: EditorialArticleDetail = {
        ...prevArticle,
        is_read: current ? current.is_read : prevArticle.is_read,
        is_bookmarked: current ? current.is_bookmarked : prevArticle.is_bookmarked,
        themes: current ? current.themes : prevArticle.themes,
        annotations: restoredAnns,
        annotation_count: restoredAnns.length,
      };
      setCachedArticleInternal(restoredArticle);
      patchCachedArticleSummaryInternal(articleId, {
        title: restoredArticle.title,
        word_count: restoredArticle.word_count,
        reading_time_min: restoredArticle.reading_time_min,
        summary: restoredArticle.summary,
        annotation_count: restoredArticle.annotation_count,
      });
      notebookCache.clear();
      emit();
      return {
        ok: false,
        error: err instanceof Error ? err.message : "Failed to save edited article",
      };
    } finally {
      activeSaveDeletedIds.delete(saveSeq);
      endArticleMutation(articleId);
      endSync();
    }
  }

  function resolveTempEditWaiters(tempId: string, res: MutationResult<EditorialAnnotation>): void {
    const waiters = pendingTempEditWaiters.get(tempId);
    if (!waiters) return;
    pendingTempEditWaiters.delete(tempId);
    for (const resolve of waiters) {
      resolve(res);
    }
  }

  function createAnnotation(input: CreateAnnotationInput): CreateAnnotationHandle {
    const targetArticleId = input.article_id;
    if (isVisitorLocalMode()) {
      const cachedArticle = articleCache.get(targetArticleId);
      const summary = findFeedSummary(targetArticleId);
      const created = createVisitorAnnotation(
        input,
        cachedArticle ?? summary ?? undefined
      );
      if (cachedArticle) {
        const nextAnnotations = [...cachedArticle.annotations, created];
        setCachedArticleInternal({
          ...cachedArticle,
          annotations: nextAnnotations,
          annotation_count: nextAnnotations.length,
        });
        patchCachedArticleSummaryInternal(targetArticleId, {
          annotation_count: nextAnnotations.length,
        });
      } else if (summary) {
        patchCachedArticleSummaryInternal(targetArticleId, {
          annotation_count: summary.annotation_count + 1,
        });
      }
      notebookCache.clear();
      emit();
      return {
        tempId: created.id,
        promise: Promise.resolve({ ok: true, tempId: created.id, data: created }),
      };
    }

    const tempId = `temp_${Date.now().toString(36)}_${tempSeq++}_${Math.random()
      .toString(36)
      .slice(2, 6)}`;
    const nowIso = new Date().toISOString();
    const optimisticAnn: EditorialAnnotation = {
      id: tempId,
      article_id: targetArticleId,
      paragraph_index: input.paragraph_index,
      start_offset: input.start_offset,
      end_offset: input.end_offset,
      quote_text: input.quote_text,
      note_type: input.note_type,
      theme_id: input.theme_id ?? null,
      note_body: input.note_body ?? "",
      created_at: nowIso,
      updated_at: nowIso,
    };

    tempIdToArticleId.set(tempId, targetArticleId);
    beginArticleMutation(targetArticleId);

    const cached = articleCache.get(targetArticleId);
    if (cached) {
      const nextAnnotations = [...cached.annotations, optimisticAnn];
      setCachedArticleInternal({
        ...cached,
        annotations: nextAnnotations,
        annotation_count: nextAnnotations.length,
      });
      patchCachedArticleSummaryInternal(targetArticleId, {
        annotation_count: nextAnnotations.length,
      });
    } else {
      const summary = findFeedSummary(targetArticleId);
      if (summary) {
        patchCachedArticleSummaryInternal(targetArticleId, {
          annotation_count: summary.annotation_count + 1,
        });
      }
    }
    notebookCache.clear();
    beginSync();

    const req = transport.createAnnotation(input);
    optimistic.pendingCreates.set(tempId, req);

    const promise = req
      .then(async (created) => {
        optimistic.pendingCreates.delete(tempId);

        if (deletedArticleIds.has(targetArticleId)) {
          optimistic.cancelledTempIds.delete(tempId);
          optimistic.pendingTempEdits.delete(tempId);
          tempIdToArticleId.delete(tempId);
          resolveTempEditWaiters(tempId, {
            ok: false,
            stale: true,
            error: "Editorial was deleted",
          });
          emit();
          return { ok: false, tempId, error: "Editorial was deleted" };
        }

        if (optimistic.cancelledTempIds.has(tempId)) {
          optimistic.cancelledTempIds.delete(tempId);
          optimistic.pendingTempEdits.delete(tempId);
          tempIdToArticleId.delete(tempId);
          resolveTempEditWaiters(tempId, { ok: true, data: created });

          addPendingDelete(created.id);
          beginArticleMutation(targetArticleId);
          beginSync();
          try {
            await transport.deleteAnnotation(created.id);
            recordDeletedDuringSave(targetArticleId, created.id);
            recordDeletedDuringNotebookLoad(created.id);
            stripAnnotationFromNotebookCaches(created.id);
          } catch {
            notebookCache.clear();
          } finally {
            removePendingDelete(created.id);
            const latestAfterCleanup = articleCache.get(targetArticleId);
            if (
              latestAfterCleanup &&
              latestAfterCleanup.annotations.some((a) => a.id === created.id)
            ) {
              const filtered = latestAfterCleanup.annotations.filter((a) => a.id !== created.id);
              setCachedArticleInternal({
                ...latestAfterCleanup,
                annotations: filtered,
                annotation_count: filtered.length,
              });
              patchCachedArticleSummaryInternal(targetArticleId, {
                annotation_count: filtered.length,
              });
            }
            endArticleMutation(targetArticleId);
            endSync();
          }
          return { ok: true, tempId, data: created, cancelled: true };
        }

        optimistic.tempToRealId.set(tempId, created.id);
        tempIdToArticleId.delete(tempId);
        const queuedEdit = optimistic.pendingTempEdits.get(tempId);
        if (queuedEdit) {
          optimistic.pendingTempEdits.delete(tempId);
        }

        const reconciled: EditorialAnnotation = queuedEdit
          ? {
              ...created,
              note_type: queuedEdit.note_type ?? created.note_type,
              theme_id:
                queuedEdit.theme_id !== undefined ? queuedEdit.theme_id : created.theme_id,
              note_body: queuedEdit.note_body ?? created.note_body,
            }
          : created;

        const latestArticle = articleCache.get(targetArticleId);
        if (latestArticle) {
          const updatedAnns = latestArticle.annotations.map((item) =>
            item.id === tempId ? reconciled : item
          );
          setCachedArticleInternal({
            ...latestArticle,
            annotations: updatedAnns,
            annotation_count: updatedAnns.length,
          });
        }
        notebookCache.clear();
        emit();

        if (queuedEdit) {
          const editRev = (annotationUpdateRevs.get(created.id) ?? 0) + 1;
          annotationUpdateRevs.set(created.id, editRev);
          pendingAnnotationUpdates.set(created.id, {
            rev: editRev,
            note_type: reconciled.note_type,
            theme_id: reconciled.theme_id,
            note_body: reconciled.note_body,
            updated_at: reconciled.updated_at,
            base: {
              note_type: created.note_type,
              theme_id: created.theme_id,
              note_body: created.note_body,
              updated_at: created.updated_at,
            },
          });
          beginArticleMutation(targetArticleId);
          beginSync();
          try {
            const finalAnn = await transport.updateAnnotation(created.id, queuedEdit);
            if (pendingAnnotationUpdates.get(created.id)?.rev === editRev) {
              pendingAnnotationUpdates.delete(created.id);
            }
            if (deletedArticleIds.has(targetArticleId)) {
              const editRes: MutationResult<EditorialAnnotation> = {
                ok: false,
                stale: true,
                error: "Editorial was deleted",
              };
              resolveTempEditWaiters(tempId, editRes);
              return { ok: false, tempId, error: "Editorial was deleted" };
            }
            if (annotationUpdateRevs.get(created.id) === editRev) {
              recordUpdatedDuringNotebookLoad(finalAnn);
              const currentAfterEdit = articleCache.get(targetArticleId);
              if (currentAfterEdit) {
                setCachedArticleInternal({
                  ...currentAfterEdit,
                  annotations: currentAfterEdit.annotations.map((item) =>
                    item.id === created.id || item.id === tempId ? finalAnn : item
                  ),
                });
              }
              notebookCache.clear();
              emit();
            }
            const editRes: MutationResult<EditorialAnnotation> = { ok: true, data: finalAnn };
            resolveTempEditWaiters(tempId, editRes);
            return { ok: true, tempId, data: finalAnn };
          } catch (err) {
            if (pendingAnnotationUpdates.get(created.id)?.rev === editRev) {
              pendingAnnotationUpdates.delete(created.id);
            }
            if (deletedArticleIds.has(targetArticleId)) {
              const editRes: MutationResult<EditorialAnnotation> = {
                ok: false,
                stale: true,
                error: "Editorial was deleted",
              };
              resolveTempEditWaiters(tempId, editRes);
              return { ok: false, tempId, error: "Editorial was deleted" };
            }
            const msg = err instanceof Error ? err.message : "Failed to update highlight";
            if (annotationUpdateRevs.get(created.id) === editRev) {
              const currentAfterFail = articleCache.get(targetArticleId);
              if (currentAfterFail) {
                setCachedArticleInternal({
                  ...currentAfterFail,
                  annotations: currentAfterFail.annotations.map((item) =>
                    item.id === created.id || item.id === tempId ? created : item
                  ),
                });
              }
              notebookCache.clear();
              emit();
            }
            const editRes: MutationResult<EditorialAnnotation> = {
              ok: false,
              data: created,
              error: msg,
            };
            resolveTempEditWaiters(tempId, editRes);
            return { ok: false, tempId, data: created, error: msg };
          } finally {
            endArticleMutation(targetArticleId);
            endSync();
          }
        }

        return { ok: true, tempId, data: created };
      })
      .catch((err) => {
        const wasCancelled = optimistic.cancelledTempIds.has(tempId);
        optimistic.pendingCreates.delete(tempId);
        optimistic.cancelledTempIds.delete(tempId);
        optimistic.pendingTempEdits.delete(tempId);
        tempIdToArticleId.delete(tempId);

        const msg = err instanceof Error ? err.message : "Failed to save highlight";
        resolveTempEditWaiters(tempId, { ok: false, error: msg });

        if (!deletedArticleIds.has(targetArticleId)) {
          const latest = articleCache.get(targetArticleId);
          if (latest) {
            const filtered = latest.annotations.filter((item) => item.id !== tempId);
            setCachedArticleInternal({
              ...latest,
              annotations: filtered,
              annotation_count: filtered.length,
            });
            patchCachedArticleSummaryInternal(targetArticleId, {
              annotation_count: filtered.length,
            });
          } else if (!wasCancelled) {
            const summary = findFeedSummary(targetArticleId);
            if (summary) {
              patchCachedArticleSummaryInternal(targetArticleId, {
                annotation_count: Math.max(0, summary.annotation_count - 1),
              });
            }
          }
          notebookCache.clear();
          emit();
        }
        return {
          ok: false,
          tempId,
          error: `Could not save highlight: ${msg}`,
        };
      })
      .finally(() => {
        endArticleMutation(targetArticleId);
        endSync();
      });

    return { tempId, promise };
  }

  async function updateAnnotation(
    articleId: string,
    annotationId: string,
    input: UpdateAnnotationInput
  ): Promise<MutationResult<EditorialAnnotation>> {
    if (deletedArticleIds.has(articleId) || hasPendingArticleDelete(articleId)) {
      return { ok: false, stale: true, error: "Editorial was deleted" };
    }
    const resolvedId = optimistic.tempToRealId.get(annotationId) ?? annotationId;
    const cached = articleCache.get(articleId);
    const snapshot = cached?.annotations.find(
      (item) => item.id === annotationId || item.id === resolvedId
    );
    if (!cached || !snapshot) {
      return { ok: false, error: "Annotation not found" };
    }

    const optimisticAnn: EditorialAnnotation = {
      ...snapshot,
      note_type: input.note_type ?? snapshot.note_type,
      theme_id: input.theme_id !== undefined ? input.theme_id : snapshot.theme_id,
      note_body: input.note_body ?? snapshot.note_body,
      updated_at: new Date().toISOString(),
    };

    bumpArticleEpoch(articleId);
    setCachedArticleInternal({
      ...cached,
      annotations: cached.annotations.map((item) =>
        item.id === annotationId || item.id === resolvedId ? optimisticAnn : item
      ),
    });
    if (isVisitorLocalMode()) {
      const updated = updateVisitorAnnotation(annotationId, input);
      notebookCache.clear();
      emit();
      return { ok: true, data: updated ?? optimisticAnn };
    }
    notebookCache.clear();
    emit();

    if (optimistic.pendingCreates.has(annotationId)) {
      optimistic.pendingTempEdits.set(annotationId, {
        ...(optimistic.pendingTempEdits.get(annotationId) ?? {}),
        ...input,
      });
      return new Promise<MutationResult<EditorialAnnotation>>((resolve) => {
        const list = pendingTempEditWaiters.get(annotationId) ?? [];
        list.push(resolve);
        pendingTempEditWaiters.set(annotationId, list);
      });
    }

    const realId = optimistic.tempToRealId.get(annotationId) ?? annotationId;
    const rev = (annotationUpdateRevs.get(realId) ?? 0) + 1;
    annotationUpdateRevs.set(realId, rev);
    const prevPending = pendingAnnotationUpdates.get(realId);
    const baseFields = prevPending?.base ?? {
      note_type: snapshot.note_type,
      theme_id: snapshot.theme_id,
      note_body: snapshot.note_body,
      updated_at: snapshot.updated_at,
    };
    pendingAnnotationUpdates.set(realId, {
      rev,
      note_type: optimisticAnn.note_type,
      theme_id: optimisticAnn.theme_id,
      note_body: optimisticAnn.note_body,
      updated_at: optimisticAnn.updated_at,
      base: baseFields,
    });
    beginArticleMutation(articleId);
    beginSync();

    try {
      const updated = await transport.updateAnnotation(realId, input);
      const pendingEntry = pendingAnnotationUpdates.get(realId);
      if (pendingEntry) {
        if (pendingEntry.rev === rev) {
          pendingAnnotationUpdates.delete(realId);
        } else {
          pendingEntry.base = {
            note_type: updated.note_type,
            theme_id: updated.theme_id,
            note_body: updated.note_body,
            updated_at: updated.updated_at,
          };
        }
      }
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      if (annotationUpdateRevs.get(realId) !== rev) {
        return { ok: true, stale: true, data: updated };
      }
      recordUpdatedDuringNotebookLoad(updated);
      const latest = articleCache.get(articleId);
      if (latest) {
        setCachedArticleInternal({
          ...latest,
          annotations: latest.annotations.map((item) =>
            item.id === annotationId || item.id === realId ? updated : item
          ),
        });
      }
      for (const [k, items] of notebookCache.entries()) {
        if (items.some((item) => item.id === realId)) {
          notebookCache.set(
            k,
            items.map((item) =>
              item.id === realId
                ? {
                    ...item,
                    note_type: updated.note_type,
                    theme_id: updated.theme_id,
                    note_body: updated.note_body,
                    updated_at: updated.updated_at,
                  }
                : item
            )
          );
        }
      }
      emit();
      return { ok: true, data: updated };
    } catch (err) {
      const pendingEntry = pendingAnnotationUpdates.get(realId);
      if (pendingEntry?.rev === rev) {
        pendingAnnotationUpdates.delete(realId);
      }
      const msg = err instanceof Error ? err.message : "Failed to update highlight";
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      if (annotationUpdateRevs.get(realId) !== rev) {
        return { ok: false, stale: true, error: msg };
      }
      const rollbackFields = pendingEntry?.base ?? baseFields;
      const latest = articleCache.get(articleId);
      if (latest) {
        setCachedArticleInternal({
          ...latest,
          annotations: latest.annotations.map((item) =>
            item.id === annotationId || item.id === realId
              ? { ...item, ...rollbackFields }
              : item
          ),
        });
      }
      notebookCache.clear();
      emit();
      return { ok: false, error: `Could not update highlight: ${msg}` };
    } finally {
      endArticleMutation(articleId);
      endSync();
    }
  }

  async function deleteAnnotation(
    articleId: string,
    annotationId: string
  ): Promise<MutationResult<void>> {
    if (deletedArticleIds.has(articleId)) {
      return { ok: false, stale: true, error: "Editorial was deleted" };
    }
    const resolvedId = optimistic.tempToRealId.get(annotationId) ?? annotationId;
    const cached = articleCache.get(articleId);
    const snapshotIndex = cached
      ? cached.annotations.findIndex(
          (item) => item.id === annotationId || item.id === resolvedId
        )
      : -1;
    const snapshot =
      cached && snapshotIndex !== -1 ? cached.annotations[snapshotIndex] : null;
    const prevFeedCounts = snapshotFeedAnnotationCounts(articleId);

    bumpArticleEpoch(articleId);

    if (cached && snapshotIndex !== -1) {
      const nextAnnotations = cached.annotations.filter((_, idx) => idx !== snapshotIndex);
      setCachedArticleInternal({
        ...cached,
        annotations: nextAnnotations,
        annotation_count: nextAnnotations.length,
      });
      patchCachedArticleSummaryInternal(articleId, {
        annotation_count: nextAnnotations.length,
      });
    } else if (prevFeedCounts.size > 0) {
      const firstCount = prevFeedCounts.values().next().value as number;
      patchCachedArticleSummaryInternal(articleId, {
        annotation_count: Math.max(0, firstCount - 1),
      });
    }
    notebookCache.clear();
    if (isVisitorLocalMode()) {
      deleteVisitorAnnotation(annotationId);
      emit();
      return { ok: true };
    }
    emit();

    if (optimistic.pendingCreates.has(annotationId)) {
      optimistic.cancelledTempIds.add(annotationId);
      optimistic.pendingTempEdits.delete(annotationId);
      resolveTempEditWaiters(annotationId, { ok: true });
      return { ok: true };
    }

    const realId = optimistic.tempToRealId.get(annotationId) ?? annotationId;
    let pendingDeleteReleased = false;
    const releasePendingDelete = () => {
      if (!pendingDeleteReleased) {
        pendingDeleteReleased = true;
        removePendingDelete(realId);
      }
    };

    addPendingDelete(realId);
    beginArticleMutation(articleId);
    beginSync();

    try {
      await transport.deleteAnnotation(realId);
      recordDeletedDuringSave(articleId, realId);
      recordDeletedDuringNotebookLoad(realId);
      stripAnnotationFromNotebookCaches(realId);
      pendingAnnotationUpdates.delete(realId);
      releasePendingDelete();
      emit();
      return { ok: true };
    } catch (err) {
      releasePendingDelete();
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      const current = articleCache.get(articleId);
      if (current && snapshot) {
        if (!current.annotations.some((a) => a.id === snapshot.id)) {
          const restored = [...current.annotations];
          restored.splice(Math.min(snapshotIndex, restored.length), 0, snapshot);
          setCachedArticleInternal({
            ...current,
            annotations: restored,
            annotation_count: restored.length,
          });
          patchCachedArticleSummaryInternal(articleId, {
            annotation_count: restored.length,
          });
        }
      } else {
        restoreFeedAnnotationCounts(articleId, prevFeedCounts);
      }
      notebookCache.clear();
      emit();
      const msg = err instanceof Error ? err.message : "Failed to delete highlight";
      return { ok: false, error: `Could not delete highlight: ${msg}` };
    } finally {
      releasePendingDelete();
      endArticleMutation(articleId);
      endSync();
    }
  }

  function insertAnnotationAtContext<T extends { id: string }>(
    items: readonly T[],
    snapshot: T,
    snapshotIndex: number,
    prevNeighborId: string | null,
    nextNeighborId: string | null
  ): T[] {
    if (items.some((item) => item.id === snapshot.id)) {
      return [...items];
    }
    const next = [...items];
    if (prevNeighborId !== null) {
      const prevIdx = next.findIndex((item) => item.id === prevNeighborId);
      if (prevIdx !== -1) {
        next.splice(prevIdx + 1, 0, snapshot);
        return next;
      }
    }
    if (nextNeighborId !== null) {
      const nextIdx = next.findIndex((item) => item.id === nextNeighborId);
      if (nextIdx !== -1) {
        next.splice(nextIdx, 0, snapshot);
        return next;
      }
    }
    next.splice(Math.min(Math.max(0, snapshotIndex), next.length), 0, snapshot);
    return next;
  }

  async function updateNotebookAnnotation(
    annotationId: string,
    input: UpdateAnnotationInput,
    cacheKey: string,
    fallbackItems?: NotebookAnnotationItem[]
  ): Promise<MutationResult<EditorialAnnotation>> {
    const activeItems = notebookCache.get(cacheKey) ?? fallbackItems ?? [];
    const snapshot = activeItems.find((item) => item.id === annotationId);
    if (!snapshot) {
      return { ok: false, error: "Annotation not found" };
    }
    if (deletedArticleIds.has(snapshot.article_id) || hasPendingArticleDelete(snapshot.article_id)) {
      return { ok: false, stale: true, error: "Editorial was deleted" };
    }

    const otherNotebookSnapshots = new Map<string, NotebookAnnotationItem>();
    for (const [k, items] of notebookCache.entries()) {
      if (k === cacheKey) continue;
      const hit = items.find((item) => item.id === annotationId);
      if (hit) {
        otherNotebookSnapshots.set(k, hit);
      }
    }

    const currentArticle = articleCache.get(snapshot.article_id) ?? null;
    const articleAnnSnapshot =
      currentArticle?.annotations.find((ann) => ann.id === annotationId) ?? null;

    const optimisticItem: NotebookAnnotationItem = {
      ...snapshot,
      note_type: input.note_type ?? snapshot.note_type,
      theme_id: input.theme_id !== undefined ? input.theme_id : snapshot.theme_id,
      note_body: input.note_body ?? snapshot.note_body,
      updated_at: new Date().toISOString(),
    };

    if (isVisitorLocalMode()) {
      const updated = updateVisitorAnnotation(annotationId, input) ?? optimisticItem;
      const currentNb = notebookCache.get(cacheKey) ?? fallbackItems ?? [];
      touchLru(
        notebookCache,
        cacheKey,
        currentNb.map((item) => (item.id === annotationId ? updated : item)),
        NOTEBOOK_CACHE_LIMIT
      );
      if (currentArticle) {
        setCachedArticleInternal({
          ...currentArticle,
          annotations: currentArticle.annotations.map((ann) =>
            ann.id === annotationId ? updated : ann
          ),
        });
      }
      emit();
      return { ok: true, data: updated };
    }

    const rev = (annotationUpdateRevs.get(annotationId) ?? 0) + 1;
    annotationUpdateRevs.set(annotationId, rev);
    const prevPending = pendingAnnotationUpdates.get(annotationId);
    const baseFields = prevPending?.base ?? {
      note_type: snapshot.note_type,
      theme_id: snapshot.theme_id,
      note_body: snapshot.note_body,
      updated_at: snapshot.updated_at,
    };
    pendingAnnotationUpdates.set(annotationId, {
      rev,
      note_type: optimisticItem.note_type,
      theme_id: optimisticItem.theme_id,
      note_body: optimisticItem.note_body,
      updated_at: optimisticItem.updated_at,
      base: baseFields,
    });

    const nextActiveItems = activeItems.map((item) =>
      item.id === annotationId ? optimisticItem : item
    );
    touchLru(notebookCache, cacheKey, nextActiveItems, NOTEBOOK_CACHE_LIMIT);
    for (const k of otherNotebookSnapshots.keys()) {
      const items = notebookCache.get(k);
      if (!items) continue;
      notebookCache.set(
        k,
        items.map((item) =>
          item.id === annotationId
            ? {
                ...item,
                note_type: optimisticItem.note_type,
                theme_id: optimisticItem.theme_id,
                note_body: optimisticItem.note_body,
                updated_at: optimisticItem.updated_at,
              }
            : item
        )
      );
    }

    if (currentArticle) {
      setCachedArticleInternal({
        ...currentArticle,
        annotations: currentArticle.annotations.map((ann) =>
          ann.id === annotationId
            ? {
                ...ann,
                note_type: optimisticItem.note_type,
                theme_id: optimisticItem.theme_id,
                note_body: optimisticItem.note_body,
                updated_at: optimisticItem.updated_at,
              }
            : ann
        ),
      });
    }

    beginArticleMutation(snapshot.article_id);
    beginSync();

    try {
      const updated = await transport.updateAnnotation(annotationId, input);
      const pendingEntry = pendingAnnotationUpdates.get(annotationId);
      if (pendingEntry) {
        if (pendingEntry.rev === rev) {
          pendingAnnotationUpdates.delete(annotationId);
        } else {
          pendingEntry.base = {
            note_type: updated.note_type,
            theme_id: updated.theme_id,
            note_body: updated.note_body,
            updated_at: updated.updated_at,
          };
        }
      }
      if (deletedArticleIds.has(snapshot.article_id)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      if (annotationUpdateRevs.get(annotationId) !== rev) {
        return { ok: true, stale: true, data: updated };
      }
      recordUpdatedDuringNotebookLoad(updated);

      const currentNotebook = notebookCache.get(cacheKey);
      if (currentNotebook) {
        touchLru(
          notebookCache,
          cacheKey,
          currentNotebook.map((item) =>
            item.id === annotationId
              ? {
                  ...item,
                  note_type: updated.note_type,
                  theme_id: updated.theme_id,
                  note_body: updated.note_body,
                  updated_at: updated.updated_at,
                }
              : item
          ),
          NOTEBOOK_CACHE_LIMIT
        );
      }
      for (const [k, items] of notebookCache.entries()) {
        if (k === cacheKey) continue;
        if (!items.some((item) => item.id === annotationId)) continue;
        notebookCache.set(
          k,
          items.map((item) =>
            item.id === annotationId
              ? {
                  ...item,
                  note_type: updated.note_type,
                  theme_id: updated.theme_id,
                  note_body: updated.note_body,
                  updated_at: updated.updated_at,
                }
              : item
          )
        );
      }
      const latestArticle = articleCache.get(snapshot.article_id);
      if (latestArticle) {
        setCachedArticleInternal({
          ...latestArticle,
          annotations: latestArticle.annotations.map((ann) =>
            ann.id === annotationId ? updated : ann
          ),
        });
      }
      emit();
      return { ok: true, data: updated };
    } catch (err) {
      const pendingEntry = pendingAnnotationUpdates.get(annotationId);
      if (pendingEntry?.rev === rev) {
        pendingAnnotationUpdates.delete(annotationId);
      }
      const msg = err instanceof Error ? err.message : "Failed to update note";
      if (deletedArticleIds.has(snapshot.article_id)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      if (annotationUpdateRevs.get(annotationId) !== rev) {
        return { ok: false, stale: true, error: msg };
      }
      const rollbackFields = pendingEntry?.base ?? baseFields;
      const currentNotebook = notebookCache.get(cacheKey);
      if (currentNotebook) {
        touchLru(
          notebookCache,
          cacheKey,
          currentNotebook.map((item) =>
            item.id === annotationId ? { ...item, ...rollbackFields } : item
          ),
          NOTEBOOK_CACHE_LIMIT
        );
      }
      for (const [k, items] of notebookCache.entries()) {
        if (k === cacheKey) continue;
        if (!items.some((item) => item.id === annotationId)) continue;
        const origItem = otherNotebookSnapshots.get(k);
        notebookCache.set(
          k,
          items.map((item) =>
            item.id === annotationId
              ? origItem ?? { ...item, ...rollbackFields }
              : item
          )
        );
      }
      const latestArticle = articleCache.get(snapshot.article_id);
      if (latestArticle) {
        setCachedArticleInternal({
          ...latestArticle,
          annotations: latestArticle.annotations.map((ann) =>
            ann.id === annotationId
              ? articleAnnSnapshot ?? {
                  ...ann,
                  ...rollbackFields,
                }
              : ann
          ),
        });
      }
      emit();
      return {
        ok: false,
        error: msg,
      };
    } finally {
      endArticleMutation(snapshot.article_id);
      endSync();
    }
  }

  async function deleteNotebookAnnotation(
    annotationId: string,
    cacheKey: string,
    fallbackItems?: NotebookAnnotationItem[]
  ): Promise<MutationResult<void>> {
    const activeItems = notebookCache.get(cacheKey) ?? fallbackItems ?? [];
    const snapshotIndex = activeItems.findIndex((item) => item.id === annotationId);
    if (snapshotIndex === -1) {
      return { ok: false, error: "Annotation not found" };
    }
    const snapshot = activeItems[snapshotIndex];
    const prevNeighborId = snapshotIndex > 0 ? activeItems[snapshotIndex - 1].id : null;
    const nextNeighborId =
      snapshotIndex + 1 < activeItems.length ? activeItems[snapshotIndex + 1].id : null;
    const articleId = snapshot.article_id;
    if (deletedArticleIds.has(articleId)) {
      return { ok: false, stale: true, error: "Editorial was deleted" };
    }

    const otherNotebookContexts = new Map<
      string,
      {
        snapshot: NotebookAnnotationItem;
        index: number;
        prevId: string | null;
        nextId: string | null;
      }
    >();
    for (const [k, items] of notebookCache.entries()) {
      if (k === cacheKey) continue;
      const idx = items.findIndex((item) => item.id === annotationId);
      if (idx !== -1) {
        otherNotebookContexts.set(k, {
          snapshot: items[idx],
          index: idx,
          prevId: idx > 0 ? items[idx - 1].id : null,
          nextId: idx + 1 < items.length ? items[idx + 1].id : null,
        });
      }
    }

    const currentArticle = articleCache.get(articleId) ?? null;
    const articleAnnIndex = currentArticle
      ? currentArticle.annotations.findIndex((a) => a.id === annotationId)
      : -1;
    const articleAnnSnapshot =
      currentArticle && articleAnnIndex !== -1 ? currentArticle.annotations[articleAnnIndex] : null;
    const articlePrevNeighborId =
      currentArticle && articleAnnIndex > 0
        ? currentArticle.annotations[articleAnnIndex - 1].id
        : null;
    const articleNextNeighborId =
      currentArticle &&
      articleAnnIndex !== -1 &&
      articleAnnIndex + 1 < currentArticle.annotations.length
        ? currentArticle.annotations[articleAnnIndex + 1].id
        : null;

    const remaining = activeItems.filter((item) => item.id !== annotationId);
    touchLru(notebookCache, cacheKey, remaining, NOTEBOOK_CACHE_LIMIT);
    for (const k of otherNotebookContexts.keys()) {
      const items = notebookCache.get(k);
      if (items) {
        notebookCache.set(
          k,
          items.filter((item) => item.id !== annotationId)
        );
      }
    }

    if (currentArticle) {
      const hasInArticle = articleAnnIndex !== -1;
      const nextAnns = hasInArticle
        ? currentArticle.annotations.filter((a) => a.id !== annotationId)
        : currentArticle.annotations;
      const baseCount = hasInArticle
        ? currentArticle.annotations.length
        : currentArticle.annotation_count;
      const nextCount = Math.max(0, baseCount - 1);
      setCachedArticleInternal({
        ...currentArticle,
        annotations: nextAnns,
        annotation_count: nextCount,
      });
      patchCachedArticleSummaryInternal(articleId, { annotation_count: nextCount });
    } else {
      const summary = findFeedSummary(articleId);
      if (summary) {
        patchCachedArticleSummaryInternal(articleId, {
          annotation_count: Math.max(0, summary.annotation_count - 1),
        });
      }
    }

    if (isVisitorLocalMode()) {
      deleteVisitorAnnotation(annotationId);
      emit();
      return { ok: true };
    }

    let pendingDeleteReleased = false;
    const releasePendingDelete = () => {
      if (!pendingDeleteReleased) {
        pendingDeleteReleased = true;
        removePendingDelete(annotationId);
      }
    };

    addPendingDelete(annotationId);
    beginArticleMutation(articleId);
    beginSync();

    try {
      await transport.deleteAnnotation(annotationId);
      recordDeletedDuringSave(articleId, annotationId);
      recordDeletedDuringNotebookLoad(annotationId);
      stripAnnotationFromNotebookCaches(annotationId);
      pendingAnnotationUpdates.delete(annotationId);
      releasePendingDelete();
      emit();
      return { ok: true };
    } catch (err) {
      releasePendingDelete();
      if (deletedArticleIds.has(articleId)) {
        return { ok: false, stale: true, error: "Editorial was deleted" };
      }
      const currentNb = notebookCache.get(cacheKey);
      if (currentNb) {
        const restoredNb = insertAnnotationAtContext(
          currentNb,
          snapshot,
          snapshotIndex,
          prevNeighborId,
          nextNeighborId
        );
        touchLru(notebookCache, cacheKey, restoredNb, NOTEBOOK_CACHE_LIMIT);
      }
      for (const [k, ctx] of otherNotebookContexts.entries()) {
        const otherItems = notebookCache.get(k);
        if (otherItems) {
          notebookCache.set(
            k,
            insertAnnotationAtContext(otherItems, ctx.snapshot, ctx.index, ctx.prevId, ctx.nextId)
          );
        }
      }

      const latestArticle = articleCache.get(articleId);
      if (latestArticle) {
        const alreadyPresent = latestArticle.annotations.some((a) => a.id === snapshot.id);
        const restoredAnns =
          !alreadyPresent && articleAnnSnapshot
            ? insertAnnotationAtContext(
                latestArticle.annotations,
                articleAnnSnapshot,
                articleAnnIndex,
                articlePrevNeighborId,
                articleNextNeighborId
              )
            : latestArticle.annotations;
        const nextCount = alreadyPresent
          ? latestArticle.annotation_count
          : Math.max(0, latestArticle.annotation_count + 1);
        setCachedArticleInternal({
          ...latestArticle,
          annotations: restoredAnns,
          annotation_count: nextCount,
        });
        patchCachedArticleSummaryInternal(articleId, { annotation_count: nextCount });
      } else {
        const summary = findFeedSummary(articleId);
        if (summary) {
          patchCachedArticleSummaryInternal(articleId, {
            annotation_count: Math.max(0, summary.annotation_count + 1),
          });
        }
      }
      emit();
      return {
        ok: false,
        error: err instanceof Error ? err.message : "Failed to delete note",
      };
    } finally {
      releasePendingDelete();
      endArticleMutation(articleId);
      endSync();
    }
  }

  function resolveAnnotationId(id: string): string {
    return optimistic.tempToRealId.get(id) ?? id;
  }

  function getSyncState(): { pendingSyncCount: number; justSynced: boolean } {
    return {
      pendingSyncCount: optimistic.pendingSyncCount,
      justSynced: optimistic.justSynced,
    };
  }

  function clearCaches(options: { keepListeners?: boolean } = {}): void {
    clearSyncTimer();
    cachedMeta = null;
    cachedMetaAt = 0;
    inFlightMeta = null;
    articleCache.clear();
    inFlightArticles.clear();
    feedCache.clear();
    notebookCache.clear();

    optimistic.readRevs.clear();
    optimistic.bookmarkRevs.clear();
    optimistic.themesRevs.clear();
    optimistic.pendingCreates.clear();
    optimistic.tempToRealId.clear();
    optimistic.cancelledTempIds.clear();
    optimistic.pendingTempEdits.clear();
    optimistic.pendingDeletes.clear();
    optimistic.pendingSyncCount = 0;
    optimistic.justSynced = false;

    articleMutationEpoch.clear();
    inFlightArticleMutations.clear();
    tempIdToArticleId.clear();
    pendingTempEditWaiters.clear();
    pendingDeleteCounts.clear();
    activeSaveDeletedIds.clear();
    activeNotebookLoads.clear();
    annotationUpdateRevs.clear();
    pendingAnnotationUpdates.clear();
    pendingArticleDeleteCounts.clear();
    deletedArticleIds.clear();
    pendingReadValues.clear();

    if (!options.keepListeners) {
      listeners.clear();
    } else {
      emit();
    }
  }

  return {
    getTransport() {
      return transport;
    },
    setTransport(nextTransport: EditorialTransport) {
      transport = nextTransport;
      clearCaches({ keepListeners: true });
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },

    getCachedMeta,
    setCachedMeta,
    fetchMeta,

    getCachedArticle,
    getCachedArticleSummary,
    setCachedArticle,
    removeCachedArticle,
    removeCachedArticleEverywhere,
    getArticle,
    prefetchArticle,

    buildFeedCacheKey,
    getCachedFeed,
    setCachedFeed,
    loadFeed,
    invalidateFeedCaches,
    patchCachedArticleSummary,

    buildNotebookCacheKey,
    getCachedNotebook,
    setCachedNotebook,
    loadNotebook,
    invalidateNotebookCaches,
    buildExportMarkdownUrl,
    exportNotebookMarkdown,

    refreshEditorials,
    triggerGrading,
    createManualEditorial,
    importEditorialUrl,
    deleteEditorial,

    toggleRead,
    toggleBookmark,
    toggleArticleTheme,
    saveEditorialMarkdown,

    createAnnotation,
    updateAnnotation,
    deleteAnnotation,
    updateNotebookAnnotation,
    deleteNotebookAnnotation,

    resolveAnnotationId,
    getSyncState,
    hasPendingMutations,
    clearCaches,
  };
}

let activeSession: EditorialSession = createEditorialSession();

onAuthBoundary(() => {
  activeSession.clearCaches({ keepListeners: true });
});

export function getEditorialSession(): EditorialSession {
  return activeSession;
}

export function setEditorialTransport(transport: EditorialTransport): EditorialSession {
  activeSession.setTransport(transport);
  return activeSession;
}

export function resetEditorialSession(transport?: EditorialTransport): void {
  activeSession.clearCaches({ keepListeners: false });
  activeSession = createEditorialSession(transport ?? createHttpEditorialTransport());
}

export function clearEditorialCaches(): void {
  activeSession.clearCaches({ keepListeners: true });
}
