import { afterEach, describe, expect, it, vi } from "vitest";
import {
  findParagraphBounds,
  findSentenceBounds,
  findWordBounds,
  reanchorAnnotationsLocally,
  resolveParagraphOffset,
  resolveSelectionInArticle,
} from "../src/lib/editorialText";
import type { EditorialAnnotation, NoteType } from "../src/lib/editorialTypes";

function makeAnn(
  id: string,
  paragraph_index: number,
  start_offset: number,
  end_offset: number,
  quote_text = "",
  note_type: NoteType = "note"
): EditorialAnnotation {
  return {
    id,
    article_id: "art-1",
    paragraph_index,
    start_offset,
    end_offset,
    quote_text,
    note_type,
    theme_id: null,
    note_body: "",
    created_at: "2026-12-04T00:00:00Z",
    updated_at: "2026-12-04T00:00:00Z",
  };
}

describe("findWordBounds & findSentenceBounds", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("finds English word bounds and handles whitespace, punctuation, and boundaries", () => {
    const text = "Inflation rose 8.5% in 2026; don't ignore it.";
    expect(findWordBounds(text, 2, "en")).toEqual({ start: 0, end: 9, text: "Inflation" });
    expect(findWordBounds(text, 9, "en")).toBeNull(); // space
    expect(findWordBounds(text, 16, "en")).toEqual({ start: 15, end: 18, text: "8.5" });
    expect(findWordBounds(text, 32, "en")).toEqual({ start: 29, end: 34, text: "don't" });
    expect(findWordBounds(text, -1, "en")).toBeNull();
    expect(findWordBounds(text, text.length + 1, "en")).toBeNull();
    expect(findWordBounds("", 0, "en")).toBeNull();
    // End-of-text offset maps to last character (period -> null for word)
    expect(findWordBounds(text, text.length, "en")).toBeNull();
    expect(findWordBounds("Policy", 6, "en")).toEqual({ start: 0, end: 6, text: "Policy" });
  });

  it("finds Bangla word bounds including vowel signs, conjuncts, and ZWJ/ZWNJ", () => {
    const text = "বাংলাদেশের অর্থনীতি ও মূল্যস্ফীতি নিয়ন্ত্রণ।";
    expect(findWordBounds(text, 4, "bn")).toEqual({
      start: 0,
      end: 10,
      text: "বাংলাদেশের",
    });
    expect(findWordBounds(text, 25, "bn")).toEqual({
      start: 22,
      end: 33,
      text: "মূল্যস্ফীতি",
    });
    // Bangla dari punctuation should not be treated as a word
    expect(findWordBounds(text, text.length - 1, "bn")).toBeNull();

    const ligature = "র\u200c্যাংকিং এবং বাংলাদেশ\u200dের নীতি।";
    const firstWord = findWordBounds(ligature, 2, "bn");
    expect(firstWord?.text).toContain("\u200c");
  });

  it("finds trimmed sentence bounds in English and Bangla with dari (।)", () => {
    const en = "First sentence here.   Second sentence follows! Third?";
    expect(findSentenceBounds(en, 5, "en")).toEqual({
      start: 0,
      end: 20,
      text: "First sentence here.",
    });
    expect(findSentenceBounds(en, 26, "en")).toEqual({
      start: 23,
      end: 47,
      text: "Second sentence follows!",
    });
    expect(findSentenceBounds(en, en.length, "en")).toEqual({
      start: 48,
      end: en.length,
      text: "Third?",
    });

    const bn = "প্রথম বাক্য এখানে শেষ। দ্বিতীয় বাক্য শুরু হলো!";
    const s1End = bn.indexOf("।") + 1;
    expect(findSentenceBounds(bn, 4, "bn")).toEqual({
      start: 0,
      end: s1End,
      text: "প্রথম বাক্য এখানে শেষ।",
    });
    expect(findSentenceBounds(bn, s1End + 3, "bn")).toEqual({
      start: s1End + 1,
      end: bn.length,
      text: "দ্বিতীয় বাক্য শুরু হলো!",
    });
  });

  it("falls back cleanly when Intl.Segmenter is unavailable", () => {
    const RealIntl = globalThis.Intl;
    vi.stubGlobal("Intl", { ...RealIntl, Segmenter: undefined });

    const bn = "অর্থনীতি শক্তিশালী। নীতি-সহায়তা জরুরি।";
    expect(findWordBounds(bn, 3, "bn")).toEqual({
      start: 0,
      end: 8,
      text: "অর্থনীতি",
    });
    expect(findWordBounds(bn, 22, "bn")).toEqual({
      start: 20,
      end: 32,
      text: "নীতি-সহায়তা",
    });
    expect(findSentenceBounds(bn, 22, "bn")).toEqual({
      start: 20,
      end: bn.length,
      text: "নীতি-সহায়তা জরুরি।",
    });

    // Bangla/Unicode decimal matching without Intl.Segmenter
    expect(findWordBounds("৮.৫%", 0, "bn")).toEqual({ start: 0, end: 3, text: "৮.৫" });
    expect(findWordBounds("৮.৫%", 1, "bn")).toEqual({ start: 0, end: 3, text: "৮.৫" });
    expect(findWordBounds("৮.৫%", 2, "bn")).toEqual({ start: 0, end: 3, text: "৮.৫" });
    expect(findWordBounds("৮.৫%", 3, "bn")).toBeNull();

    // Trailing & inter-sentence whitespace parity with Intl.Segmenter
    expect(findSentenceBounds("Done.   ", 8, "en")).toEqual({
      start: 0,
      end: 5,
      text: "Done.",
    });
    expect(findSentenceBounds("First.   Second.", 7, "en")).toEqual({
      start: 0,
      end: 6,
      text: "First.",
    });
    expect(findSentenceBounds("   ", 1, "en")).toBeNull();
  });
});

describe("resolveParagraphOffset", () => {
  it("resolves Text nodes and Element child-index endpoints across <mark> elements", () => {
    const p = document.createElement("p");
    const t1 = document.createTextNode("Hello ");
    const mark = document.createElement("mark");
    const t2 = document.createTextNode("monetary");
    mark.appendChild(t2);
    const t3 = document.createTextNode(" policy.");
    p.append(t1, mark, t3);

    expect(resolveParagraphOffset(p, t1, 0)).toBe(0);
    expect(resolveParagraphOffset(p, t1, 4)).toBe(4);
    expect(resolveParagraphOffset(p, t2, 0)).toBe(6);
    expect(resolveParagraphOffset(p, t2, 5)).toBe(11);
    expect(resolveParagraphOffset(p, t3, 1)).toBe(15);
    expect(resolveParagraphOffset(p, t3, 8)).toBe(22);

    expect(resolveParagraphOffset(p, p, 0)).toBe(0);
    expect(resolveParagraphOffset(p, p, 1)).toBe(6);
    expect(resolveParagraphOffset(p, p, 2)).toBe(14);
    expect(resolveParagraphOffset(p, p, 3)).toBe(22);

    expect(resolveParagraphOffset(p, mark, 0)).toBe(6);
    expect(resolveParagraphOffset(p, mark, 1)).toBe(14);
  });

  it("handles nested formatting elements inside <mark>, empty text nodes, and outside nodes", () => {
    const p = document.createElement("p");
    const empty = document.createTextNode("");
    const mark = document.createElement("mark");
    const strong = document.createElement("strong");
    const innerText = document.createTextNode("core");
    strong.appendChild(innerText);
    mark.appendChild(document.createTextNode("The "));
    mark.appendChild(strong);
    p.append(empty, mark, document.createTextNode(" thesis"));

    expect(resolveParagraphOffset(p, innerText, 2)).toBe(6);
    expect(resolveParagraphOffset(p, mark, 1)).toBe(4);
    expect(resolveParagraphOffset(p, mark, 2)).toBe(8);
    expect(resolveParagraphOffset(p, empty, 5)).toBe(0);

    const outside = document.createTextNode("elsewhere");
    expect(resolveParagraphOffset(p, outside, 0)).toBeNull();
  });
});

describe("reanchorAnnotationsLocally", () => {
  it("returns empty array when newParagraphs is empty", () => {
    const ann = makeAnn("a1", 0, 0, 6, "Policy");
    expect(reanchorAnnotationsLocally([ann], [])).toEqual([]);
  });

  it("keeps unchanged exact-coordinate matches untouched", () => {
    const ann = makeAnn("a1", 0, 9, 15, "policy");
    const res = reanchorAnnotationsLocally([ann], ["Monetary **policy** works."]);
    expect(res).toEqual([ann]);
    expect(res[0]).toBe(ann);
  });

  it("re-anchors moved quotes to the nearest matching paragraph and strips Markdown coordinates", () => {
    const ann = makeAnn("a1", 1, 0, 11, "central bank");
    const paragraphs = [
      "Intro paragraph.",
      "New inserted block.",
      "## The **central bank** acts decisively.",
    ];
    const res = reanchorAnnotationsLocally([ann], paragraphs);
    expect(res).toHaveLength(1);
    expect(res[0]).toMatchObject({
      paragraph_index: 2,
      start_offset: 4,
      end_offset: 16,
      quote_text: "central bank",
    });
  });

  it("breaks distance ties toward the earlier paragraph index", () => {
    const ann = makeAnn("a1", 1, 0, 6, "reform");
    const paragraphs = [
      "Banking reform starts now.",
      "Unchanged middle paragraph.",
      "Fiscal reform follows.",
    ];
    const res = reanchorAnnotationsLocally([ann], paragraphs);
    expect(res[0]).toMatchObject({
      paragraph_index: 0,
      start_offset: 8,
      end_offset: 14,
      quote_text: "reform",
    });
  });

  it("falls back to case-insensitive quote search before clamping", () => {
    const ann = makeAnn("a1", 0, 0, 13, "Policy Rate");
    const res = reanchorAnnotationsLocally([ann], ["Headline: policy rate held steady."]);
    expect(res[0]).toMatchObject({
      paragraph_index: 0,
      start_offset: 10,
      end_offset: 21,
      quote_text: "policy rate",
    });
  });

  it("clamps coordinates when quote no longer exists and drops empty target blocks", () => {
    const annMissing = makeAnn("a1", 5, 20, 30, "removed phrase");
    const resClamped = reanchorAnnotationsLocally([annMissing], ["Short text."]);
    expect(resClamped[0]).toMatchObject({
      paragraph_index: 0,
      start_offset: 10,
      end_offset: 11,
      quote_text: ".",
    });

    const annEmptyTarget = makeAnn("a2", 0, 0, 5, "missing");
    expect(reanchorAnnotationsLocally([annEmptyTarget], ["# "])).toEqual([]);
  });
});

describe("findParagraphBounds & resolveSelectionInArticle", () => {
  it("finds trimmed paragraph bounds and returns null for blank input", () => {
    expect(findParagraphBounds("  Full policy paragraph.  ")).toEqual({
      start: 2,
      end: 24,
      text: "Full policy paragraph.",
    });
    expect(findParagraphBounds("   \n\t  ")).toBeNull();
    expect(findParagraphBounds("")).toBeNull();
  });

  it("resolves intra-paragraph, full-paragraph next-block/container boundaries, and multi-paragraph clamp", () => {
    const body = document.createElement("div");
    const p0 = document.createElement("p");
    p0.setAttribute("data-paragraph-index", "0");
    const t0 = document.createTextNode("First paragraph sentence one.");
    p0.appendChild(t0);

    const p1 = document.createElement("p");
    p1.setAttribute("data-paragraph-index", "1");
    const t1 = document.createTextNode("Second paragraph sentence two.");
    p1.appendChild(t1);

    body.append(p0, p1);
    document.body.appendChild(body);
    const plainParagraphs = [t0.nodeValue!, t1.nodeValue!];

    try {
      const setRange = (
        startNode: Node,
        startOffset: number,
        endNode: Node,
        endOffset: number
      ) => {
        const range = document.createRange();
        range.setStart(startNode, startOffset);
        range.setEnd(endNode, endOffset);
        const sel = window.getSelection();
        sel?.removeAllRanges();
        sel?.addRange(range);
        return sel;
      };

      // 1. Normal intra-paragraph selection
      const intra = resolveSelectionInArticle(body, setRange(t0, 6, t0, 15), plainParagraphs);
      expect(intra).toMatchObject({
        paragraphIndex: 0,
        startOffset: 6,
        endOffset: 15,
        quoteText: "paragraph",
        clampedMultiParagraph: false,
      });

      // 2. Full-paragraph selection ending at offset 0 of next <p>
      const fullNext = resolveSelectionInArticle(body, setRange(t0, 0, t1, 0), plainParagraphs);
      expect(fullNext).toMatchObject({
        paragraphIndex: 0,
        startOffset: 0,
        endOffset: plainParagraphs[0].length,
        quoteText: plainParagraphs[0],
        clampedMultiParagraph: false,
      });

      // 3. Full-paragraph selection ending on container boundary (.article-body, child index 1)
      const containerEnd = resolveSelectionInArticle(body, setRange(t0, 0, body, 1), plainParagraphs);
      expect(containerEnd).toMatchObject({
        paragraphIndex: 0,
        startOffset: 0,
        endOffset: plainParagraphs[0].length,
        quoteText: plainParagraphs[0],
        clampedMultiParagraph: false,
      });

      // 4. Selection starting at trailing edge of p0 and ending inside p1
      const edgeStart = resolveSelectionInArticle(
        body,
        setRange(t0, plainParagraphs[0].length, t1, 6),
        plainParagraphs
      );
      expect(edgeStart).toMatchObject({
        paragraphIndex: 1,
        startOffset: 0,
        endOffset: 6,
        quoteText: "Second",
        clampedMultiParagraph: false,
      });

      // 5. True multi-paragraph selection clamps to first paragraph with flag
      const multi = resolveSelectionInArticle(body, setRange(t0, 6, t1, 16), plainParagraphs);
      expect(multi).toMatchObject({
        paragraphIndex: 0,
        startOffset: 6,
        endOffset: plainParagraphs[0].length,
        quoteText: "paragraph sentence one.",
        clampedMultiParagraph: true,
      });
    } finally {
      window.getSelection()?.removeAllRanges();
      body.remove();
    }
  });
});
