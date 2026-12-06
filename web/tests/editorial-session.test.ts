import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import EssayNotebook from "../src/components/editorials/EssayNotebook.svelte";
import { resetAuthState } from "../src/lib/auth";
import {
  clearEditorialCaches,
  createEditorialSession,
  createHttpEditorialTransport,
  createInMemoryEditorialTransport,
  resetEditorialSession,
  setEditorialTransport,
} from "../src/lib/editorialSession";
import type {
  EditorialAnnotation,
  EditorialArticleDetail,
  EditorialsMeta,
} from "../src/lib/editorialTypes";
import { makeArticle, makeMeta } from "./editorialFixtures";

describe("EditorialSession unit contracts", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    resetAuthState();
    clearEditorialCaches();
    resetEditorialSession();
  });

  it("caches metadata with 30s SWR, deduplicates concurrent fetches, and bypasses when refreshing/grading or forced", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-04T10:00:00Z"));

    const transport = createInMemoryEditorialTransport({ meta: makeMeta() });
    const session = createEditorialSession(transport);

    const deferredMeta = transport.deferNext<EditorialsMeta>("fetchMeta");
    const p1 = session.fetchMeta();
    const p2 = session.fetchMeta();
    expect(transport.getCalls("fetchMeta")).toHaveLength(1);
    await deferredMeta.waitUntilCalled();
    deferredMeta.resolveDefault();
    await Promise.all([p1, p2]);

    // Within 30s -> served from SWR cache
    vi.advanceTimersByTime(15_000);
    await session.fetchMeta();
    expect(transport.getCalls("fetchMeta")).toHaveLength(1);

    // Forced fetch bypasses TTL
    await session.fetchMeta(true);
    expect(transport.getCalls("fetchMeta")).toHaveLength(2);

    // Past 30s -> refetches
    vi.advanceTimersByTime(31_000);
    await session.fetchMeta();
    expect(transport.getCalls("fetchMeta")).toHaveLength(3);

    // Active refreshing/grading bypasses TTL even at t+1s
    transport.setMeta({ refreshing: true });
    await session.fetchMeta(true);
    vi.advanceTimersByTime(1_000);
    await session.fetchMeta();
    expect(transport.getCalls("fetchMeta")).toHaveLength(5);
  });

  it("enforces LRU limits (40 articles, 24 feeds, 16 notebooks) and guards prefetch against concurrent mutations", async () => {
    const articles = Array.from({ length: 42 }, (_, i) =>
      makeArticle({ id: `ed_${i + 1}`, title: `Editorial ${i + 1}`, annotations: [], annotation_count: 0 })
    );
    const transport = createInMemoryEditorialTransport({ meta: makeMeta(), articles });
    const session = createEditorialSession(transport);

    // Fill 40 articles, touch ed_1 to refresh recency, add ed_41 -> ed_2 evicted
    for (let i = 1; i <= 40; i++) {
      session.setCachedArticle(articles[i - 1]);
    }
    expect(session.getCachedArticle("ed_1")?.id).toBe("ed_1");
    session.setCachedArticle(articles[40]);
    expect(session.getCachedArticle("ed_2")).toBeNull();
    expect(session.getCachedArticle("ed_1")?.id).toBe("ed_1");

    // Feed LRU limit 24
    for (let i = 1; i <= 25; i++) {
      session.setCachedFeed(`feed_${i}`, { total: 0, articles: [] });
    }
    expect(session.getCachedFeed("feed_1")).toBeNull();
    expect(session.getCachedFeed("feed_25")).not.toBeNull();

    // Notebook LRU limit 16
    for (let i = 1; i <= 17; i++) {
      session.setCachedNotebook(`nb_${i}`, []);
    }
    expect(session.getCachedNotebook("nb_1")).toBeNull();
    expect(session.getCachedNotebook("nb_17")).not.toBeNull();

    // Epoch guard: hover prefetch started before toggleBookmark cannot overwrite newer optimistic state
    session.clearCaches();
    await session.loadFeed({}, "all");
    const deferredGet = transport.deferNext<EditorialArticleDetail>("getEditorial");
    const deferredPatch = transport.deferNext<EditorialArticleDetail>("updateEditorial");

    session.prefetchArticle("ed_1");
    session.prefetchArticle("ed_1"); // deduplicated!
    expect(transport.getCalls("getEditorial")).toHaveLength(1);

    const togglePromise = session.toggleBookmark("ed_1");
    await deferredGet.waitUntilCalled();
    deferredGet.resolve(makeArticle({ id: "ed_1", is_bookmarked: false }));

    await waitFor(() => {
      // Stale prefetch must NOT overwrite optimistic is_bookmarked: true in feedCache or articleCache
      expect(session.getCachedArticleSummary("ed_1")?.is_bookmarked).toBe(true);
    });

    await deferredPatch.waitUntilCalled();
    deferredPatch.resolveDefault();
    await togglePromise;
    expect(session.getCachedArticleSummary("ed_1")?.is_bookmarked).toBe(true);
  });

  it("handles out-of-order toggle revisions across Feed and Reader and rolls back Markdown + annotation edits on navigation", async () => {
    const ed1 = makeArticle({ id: "ed_1", is_bookmarked: false, is_read: false });
    const ed2 = makeArticle({ id: "ed_2", is_bookmarked: false, is_read: false });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1, ed2],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");
    await session.getArticle("ed_2");

    // Rapid bookmark toggles: rev 1 (true) then rev 2 (false); rev 2 settles first, rev 1 rejects/resolves later
    const d1 = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const d2 = transport.deferNext<EditorialArticleDetail>("updateEditorial");

    const p1 = session.toggleBookmark("ed_1");
    expect(session.getCachedArticle("ed_1")?.is_bookmarked).toBe(true);
    const p2 = session.toggleBookmark("ed_1");
    expect(session.getCachedArticle("ed_1")?.is_bookmarked).toBe(false);

    // Independent article ed_2 read toggle uses separate rev key
    await session.toggleRead("ed_2");
    expect(session.getCachedArticle("ed_2")?.is_read).toBe(true);

    await d2.waitUntilCalled();
    d2.resolveDefault();
    await p2;

    await d1.waitUntilCalled();
    d1.reject(new Error("Stale failure should be ignored"));
    const res1 = await p1;
    expect(res1.stale).toBe(true);
    expect(session.getCachedArticle("ed_1")?.is_bookmarked).toBe(false);
    expect(session.getCachedArticleSummary("ed_1")?.is_bookmarked).toBe(false);

    // Markdown save failure preserves in-flight created annotations while rolling back title/body
    const mdDefer = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const mdPromise = session.saveEditorialMarkdown("ed_1", {
      title: "Edited Title",
      body_markdown: "Changed paragraph one.\n\nInflation reached 9.8 percent in urban centers.",
    });
    expect(session.getCachedArticle("ed_1")?.title).toBe("Edited Title");

    // In-flight annotation created while Markdown save is pending
    const annHandle = session.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 7,
      quote_text: "Changed",
      note_type: "vocabulary",
      note_body: "In-flight note",
    });
    await annHandle.promise;

    await mdDefer.waitUntilCalled();
    mdDefer.reject(new Error("Save failed"));
    const mdRes = await mdPromise;
    expect(mdRes.ok).toBe(false);
    const afterRollback = session.getCachedArticle("ed_1")!;
    expect(afterRollback.title).toBe("Restoring Credibility in Banking Governance");
    expect(afterRollback.annotations.some((a) => a.note_body === "In-flight note")).toBe(true);
    expect(afterRollback.annotations.some((a) => a.id === "ann_1")).toBe(true);

    // Delete annotation failure restores at original index
    const delDefer = transport.deferNext<void>("deleteAnnotation");
    const delPromise = session.deleteAnnotation("ed_1", "ann_1");
    expect(session.getCachedArticle("ed_1")?.annotations.some((a) => a.id === "ann_1")).toBe(false);
    await delDefer.waitUntilCalled();
    delDefer.reject(new Error("Cannot delete"));
    await delPromise;
    expect(session.getCachedArticle("ed_1")?.annotations[0].id).toBe("ann_1");
  });

  it("rolls back annotation update, notebook edit, and failed createAnnotation, and caches saved importEditorialUrl", async () => {
    const ed1 = makeArticle({ id: "ed_1", annotation_count: 1 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
      previews: {
        "https://example.com/essay": {
          title: "Imported Fiscal Reform Essay",
          source_name: "Financial Express",
          scope: "bangladesh",
          language: "en",
          url: "https://example.com/essay",
          author: "Guest Economist",
          published_at: "2026-12-04T07:00:00Z",
          word_count: 12,
          reading_time_min: 1,
          summary: "Tax-to-GDP ratio remains structurally low.",
          paragraphs: ["Tax-to-GDP ratio remains structurally low."],
          themes: ["economy_development"],
        },
      },
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");
    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    await session.loadNotebook({}, nbKey);

    // Failed updateAnnotation rolls back articleCache
    const updDefer = transport.deferNext<EditorialAnnotation>("updateAnnotation");
    const updPromise = session.updateAnnotation("ed_1", "ann_1", { note_body: "Optimistic note" });
    expect(session.getCachedArticle("ed_1")?.annotations[0].note_body).toBe("Optimistic note");
    await updDefer.waitUntilCalled();
    updDefer.reject(new Error("Patch failed"));
    const updRes = await updPromise;
    expect(updRes.ok).toBe(false);
    expect(session.getCachedArticle("ed_1")?.annotations[0].note_body).toBe(
      "Key urban inflation figure for BCS economics essay."
    );

    // Reload notebook cache, then failed updateNotebookAnnotation rolls back notebookCache + articleCache
    await session.loadNotebook({}, nbKey);
    const nbUpdDefer = transport.deferNext<EditorialAnnotation>("updateAnnotation");
    const nbUpdPromise = session.updateNotebookAnnotation("ann_1", { note_body: "NB edit" }, nbKey);
    expect(session.getCachedNotebook(nbKey)?.[0].note_body).toBe("NB edit");
    expect(session.getCachedArticle("ed_1")?.annotations[0].note_body).toBe("NB edit");
    await nbUpdDefer.waitUntilCalled();
    nbUpdDefer.reject(new Error("NB update failed"));
    const nbUpdRes = await nbUpdPromise;
    expect(nbUpdRes.ok).toBe(false);
    expect(session.getCachedNotebook(nbKey)?.[0].note_body).toBe(
      "Key urban inflation figure for BCS economics essay."
    );
    expect(session.getCachedArticle("ed_1")?.annotations[0].note_body).toBe(
      "Key urban inflation figure for BCS economics essay."
    );

    // Failed createAnnotation removes tempId and restores annotation_count
    const createDefer = transport.deferNext<EditorialAnnotation>("createAnnotation");
    const handle = session.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      note_body: "Will fail",
    });
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(2);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(2);
    await createDefer.waitUntilCalled();
    createDefer.reject(new Error("Create failed"));
    const createRes = await handle.promise;
    expect(createRes.ok).toBe(false);
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(1);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(1);

    // importEditorialUrl preview does not cache, save: true caches article and invalidates feedCache
    const preview = await session.importEditorialUrl({
      url: "https://example.com/essay",
      save: false,
    });
    expect(preview.title).toBe("Imported Fiscal Reform Essay");
    expect(session.getCachedFeed("feed_all")).not.toBeNull();

    const saved = await session.importEditorialUrl({
      url: "https://example.com/essay",
      save: true,
    });
    expect(session.getCachedArticle(saved.id)?.title).toBe("Imported Fiscal Reform Essay");
    expect(session.getCachedFeed("feed_all")).toBeNull();
  });

  it("reconciles pre-existing temp createAnnotation promoted during failing saveEditorialMarkdown without zombie duplicates", async () => {
    const ed1 = makeArticle({ id: "ed_1", annotations: [], annotation_count: 0 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");

    // 1. createAnnotation starts BEFORE saveEditorialMarkdown
    const deferredCreate = transport.deferNext<EditorialAnnotation>("createAnnotation");
    const createHandle = session.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      note_body: "Pre-existing pending note",
    });

    // 2. saveEditorialMarkdown starts while createAnnotation is still pending (prevArticle has temp_*)
    const deferredMdSave = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const mdPromise = session.saveEditorialMarkdown("ed_1", {
      title: "Edited Banking Title",
      body_markdown:
        "Resilient banking oversight requires independent supervision.\n\nInflation reached 9.8 percent.",
    });

    // 3. createAnnotation resolves while saveEditorialMarkdown is still in-flight
    await deferredCreate.waitUntilCalled();
    deferredCreate.resolveDefault();
    const createRes = await createHandle.promise;
    expect(createRes.ok).toBe(true);
    const realId = createRes.data!.id;

    // 4. saveEditorialMarkdown rejects -> must NOT duplicate realId alongside zombie temp_*
    await deferredMdSave.waitUntilCalled();
    deferredMdSave.reject(new Error("Markdown save failed"));
    const mdRes = await mdPromise;
    expect(mdRes.ok).toBe(false);

    const cached = session.getCachedArticle("ed_1")!;
    expect(cached.title).toBe("Restoring Credibility in Banking Governance");
    expect(cached.annotations.some((a) => a.id.startsWith("temp_"))).toBe(false);
    expect(cached.annotations.map((a) => a.id)).toEqual([realId]);
    expect(cached.annotation_count).toBe(1);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(1);
  });

  it("performs surgical item-level rollback for concurrent deleteNotebookAnnotation and updateNotebookAnnotation", async () => {
    const a1 = {
      id: "a1",
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary" as const,
      theme_id: "economy_development",
      note_body: "Note one",
      created_at: "2026-12-04T08:10:00Z",
      updated_at: "2026-12-04T08:10:00Z",
    };
    const a2 = {
      id: "a2",
      article_id: "ed_1",
      paragraph_index: 1,
      start_offset: 18,
      end_offset: 29,
      quote_text: "9.8 percent",
      note_type: "data_stat" as const,
      theme_id: "economy_development",
      note_body: "Note two",
      created_at: "2026-12-04T08:11:00Z",
      updated_at: "2026-12-04T08:11:00Z",
    };
    const ed1 = makeArticle({ id: "ed_1", annotations: [a1, a2], annotation_count: 2 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");
    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    await session.loadNotebook({}, nbKey);

    // Concurrent deletes: a1 fails, a2 succeeds -> a2 must NOT be resurrected
    const del1 = transport.deferNext<void>("deleteAnnotation");
    const del2 = transport.deferNext<void>("deleteAnnotation");

    const pDel1 = session.deleteNotebookAnnotation("a1", nbKey);
    const pDel2 = session.deleteNotebookAnnotation("a2", nbKey);

    expect(session.getCachedNotebook(nbKey)).toEqual([]);
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(0);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);

    await del2.waitUntilCalled();
    del2.resolve(undefined);
    await del1.waitUntilCalled();
    del1.reject(new Error("Delete a1 failed"));

    const [res1, res2] = await Promise.all([pDel1, pDel2]);
    expect(res1.ok).toBe(false);
    expect(res2.ok).toBe(true);
    expect(session.getCachedNotebook(nbKey)?.map((a) => a.id)).toEqual(["a1"]);
    expect(session.getCachedArticle("ed_1")?.annotations.map((a) => a.id)).toEqual(["a1"]);
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(1);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(1);

    // Concurrent updates: reload [a1, a2_fresh], update a1 (fails) and a2_fresh (succeeds) -> a2_fresh edit preserved
    const ed2 = makeArticle({
      id: "ed_2",
      annotations: [
        { ...a1, id: "u1", article_id: "ed_2" },
        { ...a2, id: "u2", article_id: "ed_2" },
      ],
      annotation_count: 2,
    });
    const transport2 = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed2],
    });
    const session2 = createEditorialSession(transport2);
    await session2.getArticle("ed_2");
    await session2.loadNotebook({}, nbKey);

    const upd1 = transport2.deferNext<EditorialAnnotation>("updateAnnotation");
    const upd2 = transport2.deferNext<EditorialAnnotation>("updateAnnotation");
    const pUpd1 = session2.updateNotebookAnnotation("u1", { note_body: "u1 failed edit" }, nbKey);
    const pUpd2 = session2.updateNotebookAnnotation("u2", { note_body: "u2 winning edit" }, nbKey);

    await upd2.waitUntilCalled();
    upd2.resolveDefault();
    await upd1.waitUntilCalled();
    upd1.reject(new Error("Update u1 failed"));

    const [uRes1, uRes2] = await Promise.all([pUpd1, pUpd2]);
    expect(uRes1.ok).toBe(false);
    expect(uRes2.ok).toBe(true);
    expect(session2.getCachedNotebook(nbKey)?.find((a) => a.id === "u1")?.note_body).toBe("Note one");
    expect(session2.getCachedNotebook(nbKey)?.find((a) => a.id === "u2")?.note_body).toBe(
      "u2 winning edit"
    );
    expect(session2.getCachedArticle("ed_2")?.annotations.find((a) => a.id === "u1")?.note_body).toBe(
      "Note one"
    );
    expect(session2.getCachedArticle("ed_2")?.annotations.find((a) => a.id === "u2")?.note_body).toBe(
      "u2 winning edit"
    );
  });

  it("does not clobber concurrent toggleRead when toggleBookmark settles", async () => {
    const ed1 = makeArticle({ id: "ed_1", is_bookmarked: false, is_read: false });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");

    const deferredBookmark = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const deferredRead = transport.deferNext<EditorialArticleDetail>("updateEditorial");

    const pBookmark = session.toggleBookmark("ed_1");
    const pRead = session.toggleRead("ed_1");
    expect(session.getCachedArticle("ed_1")?.is_bookmarked).toBe(true);
    expect(session.getCachedArticle("ed_1")?.is_read).toBe(true);

    // toggleRead settles with is_read: true
    await deferredRead.waitUntilCalled();
    deferredRead.resolve({ ...ed1, is_read: true, is_bookmarked: false });
    await pRead;

    // Older toggleBookmark settles with stale is_read: false -> must NOT clobber is_read
    await deferredBookmark.waitUntilCalled();
    deferredBookmark.resolve({ ...ed1, is_bookmarked: true, is_read: false });
    await pBookmark;

    expect(session.getCachedArticle("ed_1")?.is_bookmarked).toBe(true);
    expect(session.getCachedArticle("ed_1")?.is_read).toBe(true);
    expect(session.getCachedArticleSummary("ed_1")?.is_bookmarked).toBe(true);
    expect(session.getCachedArticleSummary("ed_1")?.is_read).toBe(true);
  });

  it("does not double-decrement feedCache annotation_count when cancelled temp createAnnotation rejects after articleCache eviction", async () => {
    const articles = Array.from({ length: 42 }, (_, i) =>
      makeArticle({
        id: `ed_${i + 1}`,
        title: `Editorial ${i + 1}`,
        annotations:
          i === 0
            ? [
                {
                  id: "ann_1",
                  article_id: "ed_1",
                  paragraph_index: 1,
                  start_offset: 18,
                  end_offset: 29,
                  quote_text: "9.8 percent",
                  note_type: "data_stat",
                  theme_id: "economy_development",
                  note_body: "Initial note",
                  created_at: "2026-12-04T08:10:00Z",
                  updated_at: "2026-12-04T08:10:00Z",
                },
              ]
            : [],
        annotation_count: i === 0 ? 1 : 0,
      })
    );
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles,
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({ limit: 50 }, "feed_all");
    await session.getArticle("ed_1");

    const deferredCreate = transport.deferNext<EditorialAnnotation>("createAnnotation");
    const handle = session.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      note_body: "Cancelled temp note",
    });
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(2);

    // Cancel tempId while createAnnotation is pending -> count returns to 1
    await session.deleteAnnotation("ed_1", handle.tempId);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(1);

    // Evict ed_1 from articleCache (>40 entries)
    for (let i = 2; i <= 42; i++) {
      session.setCachedArticle(articles[i - 1]);
    }
    expect(session.getCachedArticle("ed_1")).toBeNull();

    // Now createAnnotation rejects -> feedCache summary count must remain 1 (NOT 0!)
    await deferredCreate.waitUntilCalled();
    deferredCreate.reject(new Error("Create failed"));
    await handle.promise;
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(1);
  });

  it("does not resurrect annotations deleted while saveEditorialMarkdown is in-flight when save fails (b.2-4)", async () => {
    const ed1 = makeArticle({ id: "ed_1", annotation_count: 1 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");

    const deferredMdSave = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const mdPromise = session.saveEditorialMarkdown("ed_1", {
      title: "Edited Banking Title",
      body_markdown: "Updated paragraph one.\n\nInflation reached 9.8 percent in urban centers.",
    });

    // Delete pre-existing real annotation ann_1 while Markdown save is pending
    const deferredDelete = transport.deferNext<void>("deleteAnnotation");
    const delPromise = session.deleteAnnotation("ed_1", "ann_1");
    expect(session.getCachedArticle("ed_1")?.annotations).toEqual([]);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);

    await deferredDelete.waitUntilCalled();
    deferredDelete.resolve(undefined);
    await delPromise;

    // Now Markdown save fails -> ann_1 MUST NOT be resurrected
    await deferredMdSave.waitUntilCalled();
    deferredMdSave.reject(new Error("409 Conflict"));
    const mdRes = await mdPromise;
    expect(mdRes.ok).toBe(false);

    const cached = session.getCachedArticle("ed_1")!;
    expect(cached.title).toBe("Restoring Credibility in Banking Governance");
    expect(cached.annotations).toEqual([]);
    expect(cached.annotation_count).toBe(0);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);

    // Also verify when deleteAnnotation is still in-flight and articleCache was evicted mid-save
    const articles = Array.from({ length: 42 }, (_, i) =>
      makeArticle({
        id: `evict_${i + 1}`,
        title: `Evict ${i + 1}`,
        annotations:
          i === 0
            ? [
                {
                  id: "ann_evict_1",
                  article_id: "evict_1",
                  paragraph_index: 0,
                  start_offset: 0,
                  end_offset: 9,
                  quote_text: "Resilient",
                  note_type: "vocabulary",
                  theme_id: "economy_development",
                  note_body: "Will be deleted while evicted",
                  created_at: "2026-12-04T08:10:00Z",
                  updated_at: "2026-12-04T08:10:00Z",
                },
              ]
            : [],
        annotation_count: i === 0 ? 1 : 0,
      })
    );
    const transport2 = createInMemoryEditorialTransport({ meta: makeMeta(), articles });
    const session2 = createEditorialSession(transport2);
    await session2.loadFeed({ limit: 50 }, "feed_all");
    await session2.getArticle("evict_1");

    const deferredMd2 = transport2.deferNext<EditorialArticleDetail>("updateEditorial");
    const mdPromise2 = session2.saveEditorialMarkdown("evict_1", {
      title: "Edited Evict Title",
      body_markdown: "Resilient banking oversight requires independent supervision.",
    });

    const deferredDel2 = transport2.deferNext<void>("deleteAnnotation");
    const delPromise2 = session2.deleteAnnotation("evict_1", "ann_evict_1");
    await deferredDel2.waitUntilCalled();

    for (let i = 2; i <= 42; i++) {
      session2.setCachedArticle(articles[i - 1]);
    }
    expect(session2.getCachedArticle("evict_1")).toBeNull();

    await deferredMd2.waitUntilCalled();
    deferredMd2.reject(new Error("Save failed"));
    await mdPromise2;

    expect(session2.getCachedArticle("evict_1")?.annotations).toEqual([]);
    expect(session2.getCachedArticleSummary("evict_1")?.annotation_count).toBe(0);

    deferredDel2.resolve(undefined);
    await delPromise2;
    expect(session2.getCachedArticle("evict_1")?.annotations).toEqual([]);
    expect(session2.getCachedArticleSummary("evict_1")?.annotation_count).toBe(0);
  });

  it("does not resurrect cancelled createAnnotation when saveEditorialMarkdown settles while cleanup delete is in-flight (b.2-2b)", async () => {
    const ed1 = makeArticle({ id: "ed_1", annotations: [], annotation_count: 0 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");

    const deferredCreate = transport.deferNext<EditorialAnnotation>("createAnnotation");
    const createHandle = session.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      note_body: "Cancelled while save pending",
    });

    const deferredMdSave = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const mdPromise = session.saveEditorialMarkdown("ed_1", {
      title: "Edited Banking Title",
      body_markdown:
        "Resilient banking oversight requires independent supervision.\n\nInflation reached 9.8 percent.",
    });

    // Cancel temp annotation while both create and save are pending
    await session.deleteAnnotation("ed_1", createHandle.tempId);
    expect(session.getCachedArticle("ed_1")?.annotations).toEqual([]);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);

    // createAnnotation resolves on server -> cleanup deleteAnnotation starts and stays in-flight
    const deferredCleanupDelete = transport.deferNext<void>("deleteAnnotation");
    await deferredCreate.waitUntilCalled();
    deferredCreate.resolveDefault();
    await deferredCleanupDelete.waitUntilCalled();

    // saveEditorialMarkdown settles with stale server snapshot still containing ann_mem_1
    await deferredMdSave.waitUntilCalled();
    deferredMdSave.resolveDefault();
    const mdRes = await mdPromise;
    expect(mdRes.ok).toBe(true);

    // ann_mem_1 MUST NOT reappear in articleCache or feedCache
    expect(session.getCachedArticle("ed_1")?.annotations).toEqual([]);
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(0);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);

    deferredCleanupDelete.resolve(undefined);
    const createRes = await createHandle.promise;
    expect(createRes.cancelled).toBe(true);
    expect(session.getCachedArticle("ed_1")?.annotations).toEqual([]);
    expect(session.getCachedArticleSummary("ed_1")?.annotation_count).toBe(0);
  });

  it("leaves notebookCache uncached rather than poisoning with [snapshot] when delete fails after cache clear (a.3-4)", async () => {
    const a1: EditorialAnnotation = {
      id: "a1",
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      theme_id: "economy_development",
      note_body: "Note one",
      created_at: "2026-12-04T08:10:00Z",
      updated_at: "2026-12-04T08:10:00Z",
    };
    const a2: EditorialAnnotation = {
      id: "a2",
      article_id: "ed_1",
      paragraph_index: 1,
      start_offset: 18,
      end_offset: 29,
      quote_text: "9.8 percent",
      note_type: "data_stat",
      theme_id: "economy_development",
      note_body: "Note two",
      created_at: "2026-12-04T08:11:00Z",
      updated_at: "2026-12-04T08:11:00Z",
    };
    const ed1 = makeArticle({ id: "ed_1", annotations: [a1, a2], annotation_count: 2 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.getArticle("ed_1");
    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    await session.loadNotebook({}, nbKey);

    const deferredDel = transport.deferNext<void>("deleteAnnotation");
    const delPromise = session.deleteNotebookAnnotation("a1", nbKey);
    await deferredDel.waitUntilCalled();

    session.invalidateNotebookCaches();
    expect(session.getCachedNotebook(nbKey)).toBeNull();

    deferredDel.reject(new Error("Delete failed"));
    const res = await delPromise;
    expect(res.ok).toBe(false);

    // Must remain uncached (null), NOT poisoned with a truncated [a1] array
    expect(session.getCachedNotebook(nbKey)).toBeNull();
    expect(session.getCachedArticle("ed_1")?.annotations.map((a) => a.id)).toEqual(["a1", "a2"]);
    expect(session.getCachedArticle("ed_1")?.annotation_count).toBe(2);
  });

  it("does not resurrect deleted notes in EssayNotebook UI or notebookCache when loadNotebook races with deleteNotebookAnnotation (a.3-4d, a.3-4e)", async () => {
    const baseAnn = (id: string, quote: string, body: string): EditorialAnnotation => ({
      id,
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: quote.length,
      quote_text: quote,
      note_type: "vocabulary",
      theme_id: "economy_development",
      note_body: body,
      created_at: "2026-12-04T08:10:00Z",
      updated_at: "2026-12-04T08:10:00Z",
    });
    const a1 = baseAnn("a1", "Alpha quote", "Alpha note");
    const a2 = baseAnn("a2", "Beta quote", "Beta note");
    const a3 = baseAnn("a3", "Gamma quote", "Gamma note");
    const ed1 = makeArticle({ id: "ed_1", annotations: [a1, a2, a3], annotation_count: 3 });

    // (a.3-4d) Mounted EssayNotebook: concurrent delete a1 & a2 -> cache cleared -> a1 fails -> loadNotebook while a2 DELETE in-flight
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = setEditorialTransport(transport);
    render(EssayNotebook, { onOpenArticle: () => {} });

    await waitFor(() => {
      expect(screen.getByText("Alpha quote")).toBeTruthy();
      expect(screen.getByText("Beta quote")).toBeTruthy();
      expect(screen.getByText("Gamma quote")).toBeTruthy();
    });

    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    const delA1 = transport.deferNext<void>("deleteAnnotation");
    const delA2 = transport.deferNext<void>("deleteAnnotation");

    await fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]);
    await fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await delA1.waitUntilCalled();

    await fireEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]);
    await fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await delA2.waitUntilCalled();

    session.invalidateNotebookCaches();

    // Defer the recovery loadNotebook triggered by a1 failing so we can return stale [a1, a2, a3]
    const recoveryList = transport.deferNext("listAnnotations");
    delA1.reject(new Error("Delete a1 failed"));
    await recoveryList.waitUntilCalled();
    recoveryList.resolve({
      total: 3,
      annotations: [
        {
          ...a1,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
        {
          ...a2,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
        {
          ...a3,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });

    await waitFor(() => {
      expect(screen.getByText("Alpha quote")).toBeTruthy();
      expect(screen.getByText("Gamma quote")).toBeTruthy();
      expect(screen.queryByText("Beta quote")).toBeNull();
    });
    expect(session.getCachedNotebook(nbKey)?.map((n) => n.id)).toEqual(["a1", "a3"]);

    delA2.resolve(undefined);
    await waitFor(() => {
      expect(screen.queryByText("Beta quote")).toBeNull();
      expect(session.getCachedNotebook(nbKey)?.map((n) => n.id)).toEqual(["a1", "a3"]);
    });

    // (a.3-4e) Single deleteNotebookAnnotation / deleteAnnotation / cancelled createAnnotation vs in-flight loadNotebook
    const transport2 = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [makeArticle({ id: "ed_1", annotations: [a1, a2], annotation_count: 2 })],
    });
    const session2 = createEditorialSession(transport2);
    const nbKey2 = session2.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    await session2.loadNotebook({}, nbKey2);

    // Case 1: deleteNotebookAnnotation(a1) in-flight while loadNotebook fetches stale [a1, a2]
    const delSingle = transport2.deferNext<void>("deleteAnnotation");
    const pDelSingle = session2.deleteNotebookAnnotation("a1", nbKey2);
    await delSingle.waitUntilCalled();

    const loadStale = transport2.deferNext("listAnnotations");
    const pLoad = session2.loadNotebook({}, nbKey2);
    await loadStale.waitUntilCalled();

    // Complete DELETE a1 while loadNotebook is in-flight, then resolve stale listAnnotations
    delSingle.resolveDefault();
    await pDelSingle;
    loadStale.resolve({
      total: 2,
      annotations: [
        {
          ...a1,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
        {
          ...a2,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });
    const loadedItems = await pLoad;
    expect(loadedItems.map((n) => n.id)).toEqual(["a2"]);
    expect(session2.getCachedNotebook(nbKey2)?.map((n) => n.id)).toEqual(["a2"]);

    // Case 2: deleteAnnotation(ed_1, a2) in-flight while loadNotebook resolves with stale [a2]
    await session2.getArticle("ed_1");
    const delReader = transport2.deferNext<void>("deleteAnnotation");
    const pDelReader = session2.deleteAnnotation("ed_1", "a2");
    await delReader.waitUntilCalled();

    const loadStale2 = transport2.deferNext("listAnnotations");
    const pLoad2 = session2.loadNotebook({}, nbKey2);
    await loadStale2.waitUntilCalled();
    loadStale2.resolve({
      total: 1,
      annotations: [
        {
          ...a2,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });
    const loadedItems2 = await pLoad2;
    expect(loadedItems2).toEqual([]);
    delReader.resolveDefault();
    await pDelReader;
    expect(session2.getCachedNotebook(nbKey2)).toEqual([]);

    // Case 3: cancelled createAnnotation cleanup delete settles while loadNotebook is in-flight
    const deferredCreate = transport2.deferNext<EditorialAnnotation>("createAnnotation");
    const createHandle = session2.createAnnotation({
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      note_body: "Cancelled temp",
    });
    await session2.deleteAnnotation("ed_1", createHandle.tempId);
    const deferredCleanupDel = transport2.deferNext<void>("deleteAnnotation");
    await deferredCreate.waitUntilCalled();
    deferredCreate.resolveDefault();
    await deferredCleanupDel.waitUntilCalled();

    const loadStale3 = transport2.deferNext("listAnnotations");
    const pLoad3 = session2.loadNotebook({}, nbKey2);
    await loadStale3.waitUntilCalled();

    const createdId = transport2.getArticlesSnapshot()[0].annotations[0].id;
    const createdAnn = transport2.getArticlesSnapshot()[0].annotations[0];
    deferredCleanupDel.resolveDefault();
    await createHandle.promise;

    loadStale3.resolve({
      total: 1,
      annotations: [
        {
          ...createdAnn,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });
    const loadedItems3 = await pLoad3;
    expect(loadedItems3.some((n) => n.id === createdId)).toBe(false);
    expect(session2.getCachedNotebook(nbKey2)).toEqual([]);
  });

  it("preserves optimistic and settled updateNotebookAnnotation edits across concurrent loadNotebook", async () => {
    const a1: EditorialAnnotation = {
      id: "a1",
      article_id: "ed_1",
      paragraph_index: 0,
      start_offset: 0,
      end_offset: 9,
      quote_text: "Resilient",
      note_type: "vocabulary",
      theme_id: "economy_development",
      note_body: "Original body",
      created_at: "2026-12-04T08:10:00Z",
      updated_at: "2026-12-04T08:10:00Z",
    };
    const ed1 = makeArticle({ id: "ed_1", annotations: [a1], annotation_count: 1 });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    const nbKey = session.buildNotebookCacheKey({ theme: "all", noteType: "all", q: "" });
    await session.loadNotebook({}, nbKey);

    // 1) loadNotebook settles with stale server note while updateNotebookAnnotation is in-flight
    const deferredUpd = transport.deferNext<EditorialAnnotation>("updateAnnotation");
    const pUpd = session.updateNotebookAnnotation("a1", { note_body: "Optimistic edit" }, nbKey);
    await deferredUpd.waitUntilCalled();

    const staleLoad = transport.deferNext("listAnnotations");
    const pLoad = session.loadNotebook({}, nbKey);
    await staleLoad.waitUntilCalled();
    staleLoad.resolve({
      total: 1,
      annotations: [
        {
          ...a1,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });
    const loadedDuringEdit = await pLoad;
    expect(loadedDuringEdit[0].note_body).toBe("Optimistic edit");
    expect(session.getCachedNotebook(nbKey)?.[0].note_body).toBe("Optimistic edit");

    // Failed edit still rolls back cleanly
    deferredUpd.reject(new Error("Update failed"));
    const failRes = await pUpd;
    expect(failRes.ok).toBe(false);
    expect(session.getCachedNotebook(nbKey)?.[0].note_body).toBe("Original body");

    // 2) updateNotebookAnnotation settles while loadNotebook is in-flight with stale snapshot
    const staleLoad2 = transport.deferNext("listAnnotations");
    const pLoad2 = session.loadNotebook({}, nbKey);
    await staleLoad2.waitUntilCalled();

    const updRes = await session.updateNotebookAnnotation(
      "a1",
      { note_body: "Settled winning edit" },
      nbKey
    );
    expect(updRes.ok).toBe(true);

    staleLoad2.resolve({
      total: 1,
      annotations: [
        {
          ...a1,
          article_title: ed1.title,
          source_name: ed1.source_name,
          scope: ed1.scope,
          published_at: ed1.published_at,
          article_url: ed1.url,
        },
      ],
    });
    const loadedAfterEdit = await pLoad2;
    expect(loadedAfterEdit[0].note_body).toBe("Settled winning edit");
    expect(session.getCachedNotebook(nbKey)?.[0].note_body).toBe("Settled winning edit");
  });

  it("does not resurrect a deleted editorial when in-flight saveEditorialMarkdown, getArticle, or toggleRead settles after deleteEditorial", async () => {
    const ed1 = makeArticle({ id: "ed_1" });
    const transport = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed1],
    });
    const session = createEditorialSession(transport);
    await session.loadFeed({}, "feed_all");
    await session.getArticle("ed_1");

    // Case 1: saveEditorialMarkdown in-flight -> deleteEditorial succeeds -> save resolves -> NOT resurrected
    const deferredSave1 = transport.deferNext<EditorialArticleDetail>("updateEditorial");
    const pSave1 = session.saveEditorialMarkdown("ed_1", {
      title: "Zombie Title",
      body_markdown: "Zombie body text.",
    });
    await deferredSave1.waitUntilCalled();

    await session.deleteEditorial("ed_1");
    expect(session.getCachedArticle("ed_1")).toBeNull();
    expect(session.getCachedArticleSummary("ed_1")).toBeNull();

    deferredSave1.resolve({ ...ed1, title: "Zombie Title" });
    const saveRes1 = await pSave1;
    expect(saveRes1.ok).toBe(false);
    expect(saveRes1.stale).toBe(true);
    expect(session.getCachedArticle("ed_1")).toBeNull();
    expect(session.getCachedArticleSummary("ed_1")).toBeNull();

    // Case 2: saveEditorialMarkdown in-flight -> deleteEditorial succeeds -> save rejects -> NOT resurrected
    const ed2 = makeArticle({ id: "ed_2", title: "Second Essay" });
    const transport2 = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed2],
    });
    const session2 = createEditorialSession(transport2);
    await session2.loadFeed({}, "feed_all");
    await session2.getArticle("ed_2");

    const deferredSave2 = transport2.deferNext<EditorialArticleDetail>("updateEditorial");
    const pSave2 = session2.saveEditorialMarkdown("ed_2", {
      title: "Edited Two",
      body_markdown: "Edited body two.",
    });
    await deferredSave2.waitUntilCalled();

    const deferredRead = transport2.deferNext<EditorialArticleDetail>("updateEditorial");
    const pRead = session2.toggleRead("ed_2");
    await deferredRead.waitUntilCalled();

    await session2.deleteEditorial("ed_2");
    deferredSave2.reject(new Error("404 Not Found"));
    deferredRead.reject(new Error("404 Not Found"));

    const [saveRes2, readRes] = await Promise.all([pSave2, pRead]);
    expect(saveRes2.ok).toBe(false);
    expect(saveRes2.stale).toBe(true);
    expect(readRes.ok).toBe(false);
    expect(readRes.stale).toBe(true);
    expect(session2.getCachedArticle("ed_2")).toBeNull();
    expect(session2.getCachedArticleSummary("ed_2")).toBeNull();
    expect(session2.getCachedFeed("feed_all")?.articles).toEqual([]);

    // Case 3: getArticle in-flight while deleteEditorial succeeds -> rejects and does not cache
    const ed3 = makeArticle({ id: "ed_3", title: "Third Essay" });
    const transport3 = createInMemoryEditorialTransport({
      meta: makeMeta(),
      articles: [ed3],
    });
    const session3 = createEditorialSession(transport3);
    const deferredGet = transport3.deferNext<EditorialArticleDetail>("getEditorial");
    const pGet = session3.getArticle("ed_3");
    await deferredGet.waitUntilCalled();

    await session3.deleteEditorial("ed_3");
    deferredGet.resolve(ed3);
    await expect(pGet).rejects.toThrow("Editorial was deleted");
    expect(session3.getCachedArticle("ed_3")).toBeNull();
  });
});

describe("createHttpEditorialTransport contract", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("serializes query params, maps 409 conflicts, handles 204 deletes, and extracts detail/message errors", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith("./api/editorials?")) {
        return new Response(JSON.stringify({ total: 0, articles: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "./api/editorials/refresh") {
        return new Response(
          JSON.stringify({ detail: "Editorial refresh or grading already in progress" }),
          { status: 409, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url === "./api/editorials/grade") {
        return new Response(JSON.stringify({ detail: "Busy" }), {
          status: 409,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "./api/annotations/ann_1") {
        return new Response(null, { status: 204 });
      }
      if (url === "./api/editorials/missing_detail") {
        return new Response(JSON.stringify({ detail: "Article missing" }), {
          status: 404,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "./api/editorials/missing_msg") {
        return new Response(JSON.stringify({ message: "Gateway error" }), {
          status: 502,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response("Plain error", { status: 500 });
    });

    vi.stubGlobal("fetch", fetchMock);
    const transport = createHttpEditorialTransport();

    await transport.listEditorials({
      scope: "bangladesh",
      q: "",
      theme: undefined,
      limit: 30,
    });
    expect(fetchMock.mock.calls[0][0]).toBe("./api/editorials?scope=bangladesh&limit=30");

    expect(
      transport.buildExportMarkdownUrl({ theme: "economy_development", q: "" })
    ).toBe("./api/annotations/export.md?theme=economy_development");

    expect(await transport.refreshEditorials()).toEqual({ started: false, conflict: true });
    expect(await transport.triggerGrading()).toEqual({ started: false, conflict: true });
    await expect(transport.deleteAnnotation("ann_1")).resolves.toBeUndefined();

    await expect(transport.getEditorial("missing_detail")).rejects.toThrow("Article missing");
    await expect(transport.getEditorial("missing_msg")).rejects.toThrow("Gateway error");
    await expect(transport.getEditorial("plain_500")).rejects.toThrow(
      "Failed to load editorial (500)"
    );
  });
});
