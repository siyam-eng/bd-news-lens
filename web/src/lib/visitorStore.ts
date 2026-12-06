import {
  NOTE_TYPE_ORDER,
  type BcsThemeMeta,
  type CreateAnnotationInput,
  type EditorialAnnotation,
  type EditorialArticleSummary,
  type ListAnnotationsParams,
  type NotebookAnnotationItem,
  type NoteType,
  type UpdateAnnotationInput,
  type VisitorStudyStateEntry,
} from "./editorialTypes";

export const VISITOR_STUDY_STATE_KEY = "bdnews-visitor-study-state";
export const VISITOR_ANNOTATIONS_KEY = "bdnews-visitor-annotations";

const NOTE_TYPE_HEADINGS: Record<NoteType, string> = {
  data_stat: "Data & Statistics",
  policy_concept: "Policy & Concepts",
  argument_quote: "Arguments & Quotes",
  vocabulary: "Vocabulary & Phrases",
  note: "General Notes",
};

function readStorageJson<T>(key: string, fallback: T): T {
  if (typeof localStorage === "undefined") return fallback;
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function writeStorageJson(key: string, value: unknown): void {
  if (typeof localStorage === "undefined") return;
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore storage quota or private-mode errors.
  }
}

export function getVisitorStudyStateMap(): Record<string, VisitorStudyStateEntry> {
  const raw = readStorageJson<Record<string, VisitorStudyStateEntry>>(VISITOR_STUDY_STATE_KEY, {});
  return raw && typeof raw === "object" ? raw : {};
}

export function getVisitorArticleStudyState(articleId: string): VisitorStudyStateEntry | null {
  return getVisitorStudyStateMap()[articleId] ?? null;
}

export function setVisitorStudyState(
  articleId: string,
  patch: { is_read?: boolean; is_bookmarked?: boolean }
): VisitorStudyStateEntry {
  const map = getVisitorStudyStateMap();
  const prev = map[articleId] ?? {
    is_read: false,
    is_bookmarked: false,
    updated_at: new Date().toISOString(),
  };
  const next: VisitorStudyStateEntry = {
    is_read: patch.is_read !== undefined ? patch.is_read : prev.is_read,
    is_bookmarked: patch.is_bookmarked !== undefined ? patch.is_bookmarked : prev.is_bookmarked,
    updated_at: new Date().toISOString(),
  };
  if (!next.is_read && !next.is_bookmarked) {
    delete map[articleId];
  } else {
    map[articleId] = next;
  }
  writeStorageJson(VISITOR_STUDY_STATE_KEY, map);
  return next;
}

export function getVisitorAnnotations(): NotebookAnnotationItem[] {
  const raw = readStorageJson<NotebookAnnotationItem[]>(VISITOR_ANNOTATIONS_KEY, []);
  return Array.isArray(raw) ? raw : [];
}

function saveVisitorAnnotations(items: NotebookAnnotationItem[]): void {
  writeStorageJson(VISITOR_ANNOTATIONS_KEY, items);
}

export function getVisitorArticleAnnotations(articleId: string): EditorialAnnotation[] {
  return getVisitorAnnotations()
    .filter((item) => item.article_id === articleId)
    .sort(
      (a, b) =>
        a.paragraph_index - b.paragraph_index ||
        a.start_offset - b.start_offset ||
        a.created_at.localeCompare(b.created_at)
    );
}

export function createVisitorAnnotation(
  input: CreateAnnotationInput,
  articleMeta?: Pick<
    EditorialArticleSummary,
    "title" | "source_name" | "scope" | "published_at" | "url"
  >
): NotebookAnnotationItem {
  const now = new Date().toISOString();
  const id = `local_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
  const item: NotebookAnnotationItem = {
    id,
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
    article_title: articleMeta?.title ?? "Saved Editorial",
    source_name: articleMeta?.source_name ?? "Editorial",
    scope: articleMeta?.scope ?? "bangladesh",
    published_at: articleMeta?.published_at ?? now,
    article_url: articleMeta?.url ?? null,
  };
  const all = getVisitorAnnotations();
  all.unshift(item);
  saveVisitorAnnotations(all);
  return item;
}

export function updateVisitorAnnotation(
  id: string,
  input: UpdateAnnotationInput
): NotebookAnnotationItem | null {
  const all = getVisitorAnnotations();
  const idx = all.findIndex((item) => item.id === id);
  if (idx === -1) return null;
  const current = all[idx];
  const updated: NotebookAnnotationItem = {
    ...current,
    note_type: input.note_type !== undefined ? input.note_type : current.note_type,
    theme_id: input.theme_id !== undefined ? input.theme_id : current.theme_id,
    note_body: input.note_body !== undefined ? input.note_body : current.note_body,
    updated_at: new Date().toISOString(),
  };
  all[idx] = updated;
  saveVisitorAnnotations(all);
  return updated;
}

export function deleteVisitorAnnotation(id: string): boolean {
  const all = getVisitorAnnotations();
  const next = all.filter((item) => item.id !== id);
  if (next.length === all.length) return false;
  saveVisitorAnnotations(next);
  return true;
}

export function listVisitorNotebookAnnotations(
  params: ListAnnotationsParams = {}
): NotebookAnnotationItem[] {
  const qLower = params.q?.trim().toLowerCase() ?? "";
  return getVisitorAnnotations()
    .filter((item) => {
      if (params.article_id && item.article_id !== params.article_id) return false;
      if (params.theme) {
        if (params.theme === "untagged") {
          if (item.theme_id) return false;
        } else if (item.theme_id !== params.theme) {
          return false;
        }
      }
      if (params.note_type && item.note_type !== params.note_type) return false;
      if (qLower) {
        const hay = [item.quote_text, item.note_body, item.article_title, item.source_name]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(qLower)) return false;
      }
      return true;
    })
    .sort(
      (a, b) =>
        b.created_at.localeCompare(a.created_at) ||
        a.paragraph_index - b.paragraph_index ||
        a.start_offset - b.start_offset
    );
}

export function getVisitorLocalSummary(): {
  studyStateCount: number;
  annotationCount: number;
} {
  const studyMap = getVisitorStudyStateMap();
  const studyStateCount = Object.values(studyMap).filter(
    (entry) => entry.is_read || entry.is_bookmarked
  ).length;
  const annotationCount = getVisitorAnnotations().length;
  return { studyStateCount, annotationCount };
}

export function hasVisitorLocalData(): boolean {
  const { studyStateCount, annotationCount } = getVisitorLocalSummary();
  return studyStateCount > 0 || annotationCount > 0;
}

export function buildVisitorSyncPayload(): {
  study_states: Array<{ article_id: string; is_read: boolean; is_bookmarked: boolean }>;
  annotations: CreateAnnotationInput[];
} {
  const studyMap = getVisitorStudyStateMap();
  const study_states = Object.entries(studyMap)
    .filter(([, entry]) => entry.is_read || entry.is_bookmarked)
    .map(([article_id, entry]) => ({
      article_id,
      is_read: entry.is_read,
      is_bookmarked: entry.is_bookmarked,
    }));

  const annotations = getVisitorAnnotations().map((item) => ({
    article_id: item.article_id,
    paragraph_index: item.paragraph_index,
    start_offset: item.start_offset,
    end_offset: item.end_offset,
    quote_text: item.quote_text,
    note_type: item.note_type,
    theme_id: item.theme_id,
    note_body: item.note_body,
  }));

  return { study_states, annotations };
}

export function clearVisitorLocalData(): void {
  if (typeof localStorage === "undefined") return;
  try {
    localStorage.removeItem(VISITOR_STUDY_STATE_KEY);
    localStorage.removeItem(VISITOR_ANNOTATIONS_KEY);
  } catch {
    // Ignore storage errors.
  }
}

export function renderNotebookMarkdownClient(
  annotations: NotebookAnnotationItem[],
  themes: BcsThemeMeta[]
): string {
  const lines: string[] = ["# BCS Essay Notebook", ""];
  if (annotations.length === 0) {
    lines.push("_No annotations matched the current filters._", "");
    return lines.join("\n");
  }

  const themesById = new Map(themes.map((t) => [t.id, t]));
  const byTheme = new Map<string | null, NotebookAnnotationItem[]>();
  for (const item of annotations) {
    const key = item.theme_id || null;
    const bucket = byTheme.get(key) ?? [];
    bucket.push(item);
    byTheme.set(key, bucket);
  }

  const orderedKeys: Array<string | null> = [];
  for (const theme of themes) {
    if (byTheme.has(theme.id)) orderedKeys.push(theme.id);
  }
  const extraKeys = Array.from(byTheme.keys())
    .filter((k): k is string => k !== null && !themesById.has(k))
    .sort();
  orderedKeys.push(...extraKeys);
  if (byTheme.has(null)) orderedKeys.push(null);

  for (const themeKey of orderedKeys) {
    const heading =
      themeKey === null
        ? "Untagged / General"
        : (themesById.get(themeKey)?.label ?? themeKey);
    lines.push(`## ${heading}`, "");

    const itemsInTheme = byTheme.get(themeKey) ?? [];
    for (const noteType of NOTE_TYPE_ORDER) {
      const typedItems = itemsInTheme.filter((item) => item.note_type === noteType);
      if (typedItems.length === 0) continue;
      lines.push(`### ${NOTE_TYPE_HEADINGS[noteType]}`, "");
      for (const item of typedItems) {
        const quote = item.quote_text.replace(/\n/g, " ").trim();
        lines.push(`> "${quote}"`, "");
        const body = item.note_body.trim();
        if (body) lines.push(body, "");
        const dateStr = item.published_at.slice(0, 10);
        if (item.article_url) {
          lines.push(`— ${item.source_name}, ["${item.article_title}"](${item.article_url}) (${dateStr})`, "");
        } else {
          lines.push(`— ${item.source_name}, "${item.article_title}" (${dateStr})`, "");
        }
      }
    }
  }

  return `${lines.join("\n").trimEnd()}\n`;
}

export function triggerMarkdownDownload(
  content: string,
  filename = "bcs-essay-notebook.md"
): void {
  if (typeof document === "undefined" || typeof URL === "undefined") return;
  const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL?.(url), 1000);
}
