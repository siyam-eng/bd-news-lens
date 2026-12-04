import { fetchEditorialsMeta, getEditorial } from "./editorialApi";
import type {
  EditorialAnnotation,
  EditorialArticleDetail,
  EditorialArticleSummary,
  EditorialListResponse,
  EditorialsMeta,
  NotebookAnnotationItem,
} from "./editorialTypes";
import { parseMarkdownBlock } from "./markdown";

const META_TTL_MS = 30_000;
const ARTICLE_CACHE_LIMIT = 40;
const FEED_CACHE_LIMIT = 24;
const NOTEBOOK_CACHE_LIMIT = 16;

let cachedMeta: EditorialsMeta | null = null;
let cachedMetaAt = 0;
let inFlightMeta: Promise<EditorialsMeta> | null = null;

const articleCache = new Map<string, EditorialArticleDetail>();
const inFlightArticles = new Map<string, Promise<EditorialArticleDetail>>();

const feedCache = new Map<string, EditorialListResponse>();
const notebookCache = new Map<string, NotebookAnnotationItem[]>();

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

export function getCachedMeta(): EditorialsMeta | null {
  return cachedMeta;
}

export function setCachedMeta(meta: EditorialsMeta): void {
  cachedMeta = meta;
  cachedMetaAt = Date.now();
}

export async function fetchMetaCached(force = false): Promise<EditorialsMeta> {
  const now = Date.now();
  if (!force && cachedMeta && !cachedMeta.refreshing && !cachedMeta.grading && now - cachedMetaAt < META_TTL_MS) {
    return cachedMeta;
  }
  if (!force && inFlightMeta) {
    return inFlightMeta;
  }
  const req = fetchEditorialsMeta()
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

export function getCachedArticle(id: string): EditorialArticleDetail | null {
  const hit = articleCache.get(id) ?? null;
  if (hit) {
    // Refresh recency in LRU without mutating object
    articleCache.delete(id);
    articleCache.set(id, hit);
  }
  return hit;
}

export function setCachedArticle(detail: EditorialArticleDetail): void {
  touchLru(articleCache, detail.id, detail, ARTICLE_CACHE_LIMIT);
}

export function removeCachedArticle(id: string): void {
  articleCache.delete(id);
  inFlightArticles.delete(id);
}

export function getEditorialCached(id: string): Promise<EditorialArticleDetail> {
  const existing = inFlightArticles.get(id);
  if (existing) {
    return existing;
  }
  const req = getEditorial(id)
    .then((detail) => {
      setCachedArticle(detail);
      return detail;
    })
    .finally(() => {
      if (inFlightArticles.get(id) === req) {
        inFlightArticles.delete(id);
      }
    });
  inFlightArticles.set(id, req);
  return req;
}

export function prefetchArticle(id: string): void {
  if (!id || articleCache.has(id) || inFlightArticles.has(id)) {
    return;
  }
  void getEditorialCached(id).catch(() => {
    // Silent background prefetch failure — explicit click will still surface real errors.
  });
}

export function getCachedFeed(key: string): EditorialListResponse | null {
  return feedCache.get(key) ?? null;
}

export function setCachedFeed(key: string, resp: EditorialListResponse): void {
  touchLru(feedCache, key, resp, FEED_CACHE_LIMIT);
}

export function patchCachedArticleSummary(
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

export function removeCachedArticleEverywhere(id: string): void {
  removeCachedArticle(id);
  for (const [key, entry] of feedCache.entries()) {
    const filtered = entry.articles.filter((art) => art.id !== id);
    if (filtered.length !== entry.articles.length) {
      feedCache.set(key, {
        total: Math.max(0, entry.total - (entry.articles.length - filtered.length)),
        articles: filtered,
      });
    }
  }
}

export function invalidateFeedCaches(): void {
  feedCache.clear();
}

export function getCachedNotebook(key: string): NotebookAnnotationItem[] | null {
  return notebookCache.get(key) ?? null;
}

export function setCachedNotebook(key: string, items: NotebookAnnotationItem[]): void {
  touchLru(notebookCache, key, items, NOTEBOOK_CACHE_LIMIT);
}

export function invalidateNotebookCaches(): void {
  notebookCache.clear();
}

export function reanchorAnnotationsLocally(
  annotations: EditorialAnnotation[],
  newParagraphs: string[]
): EditorialAnnotation[] {
  const newPlain = newParagraphs.map((p) => parseMarkdownBlock(p).plainText);
  if (newPlain.length === 0) return [];

  const result: EditorialAnnotation[] = [];
  for (const ann of annotations) {
    const { paragraph_index: oldP, start_offset: oldS, end_offset: oldE, quote_text: quote } = ann;
    if (
      oldP >= 0 &&
      oldP < newPlain.length &&
      oldS >= 0 &&
      oldE > oldS &&
      oldE <= newPlain[oldP].length &&
      newPlain[oldP].slice(oldS, oldE) === quote
    ) {
      result.push(ann);
      continue;
    }

    let matched: [number, number] | null = null;
    if (quote) {
      const ordered = Array.from({ length: newPlain.length }, (_, idx) => idx).sort(
        (a, b) => Math.abs(a - oldP) - Math.abs(b - oldP) || a - b
      );
      for (const idx of ordered) {
        const pos = newPlain[idx].indexOf(quote);
        if (pos !== -1) {
          matched = [idx, pos];
          break;
        }
      }
      if (matched === null) {
        const qLower = quote.toLowerCase();
        for (const idx of ordered) {
          const pos = newPlain[idx].toLowerCase().indexOf(qLower);
          if (pos !== -1) {
            matched = [idx, pos];
            break;
          }
        }
      }
    }

    if (matched !== null) {
      const [newP, newS] = matched;
      const newE = newS + quote.length;
      result.push({
        ...ann,
        paragraph_index: newP,
        start_offset: newS,
        end_offset: newE,
        quote_text: newPlain[newP].slice(newS, newE),
      });
    } else {
      const newP = Math.max(0, Math.min(oldP, newPlain.length - 1));
      const pText = newPlain[newP];
      if (!pText) continue;
      const newS = Math.max(0, Math.min(oldS, pText.length - 1));
      const newE = Math.max(newS + 1, Math.min(oldE, pText.length));
      result.push({
        ...ann,
        paragraph_index: newP,
        start_offset: newS,
        end_offset: newE,
        quote_text: pText.slice(newS, newE),
      });
    }
  }
  return result;
}

export function clearEditorialCaches(): void {
  cachedMeta = null;
  cachedMetaAt = 0;
  inFlightMeta = null;
  articleCache.clear();
  inFlightArticles.clear();
  feedCache.clear();
  notebookCache.clear();
}
