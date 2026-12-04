import { afterEach, describe, expect, it, vi } from "vitest";
import {
  findSentenceBounds,
  findWordBounds,
  resolveParagraphOffset,
  segmentParagraph,
} from "../src/lib/annotations";
import type { EditorialAnnotation, NoteType } from "../src/lib/editorialTypes";

function makeAnn(
  id: string,
  start_offset: number,
  end_offset: number,
  note_type: NoteType = "note"
): EditorialAnnotation {
  return {
    id,
    article_id: "art-1",
    paragraph_index: 0,
    start_offset,
    end_offset,
    quote_text: "",
    note_type,
    theme_id: null,
    note_body: "",
    created_at: "2026-12-04T00:00:00Z",
    updated_at: "2026-12-04T00:00:00Z",
  };
}

describe("segmentParagraph", () => {
  it("returns empty array for empty text", () => {
    expect(segmentParagraph("", [makeAnn("a1", 0, 5)])).toEqual([]);
  });

  it("returns a single plain segment when there are no annotations", () => {
    const segs = segmentParagraph("Inflation slowed slightly.", []);
    expect(segs).toEqual([
      {
        text: "Inflation slowed slightly.",
        start: 0,
        end: 26,
        annotations: [],
        primaryAnnotation: null,
      },
    ]);
  });

  it("splits a single annotation inside a paragraph", () => {
    const text = "GDP grew by 5.8 percent last year.";
    const ann = makeAnn("a1", 12, 23, "data_stat");
    const segs = segmentParagraph(text, [ann]);

    expect(segs.map((s) => [s.text, s.start, s.end, s.primaryAnnotation?.id ?? null])).toEqual([
      ["GDP grew by ", 0, 12, null],
      ["5.8 percent", 12, 23, "a1"],
      [" last year.", 23, text.length, null],
    ]);
  });

  it("handles adjacent annotations cleanly without gaps", () => {
    const text = "Fiscal policy matters.";
    const a1 = makeAnn("a1", 0, 6, "policy_concept");
    const a2 = makeAnn("a2", 6, 13, "vocabulary");
    const segs = segmentParagraph(text, [a1, a2]);

    expect(segs.map((s) => [s.text, s.primaryAnnotation?.id ?? null])).toEqual([
      ["Fiscal", "a1"],
      [" policy", "a2"],
      [" matters.", null],
    ]);
  });

  it("lets the shortest span win for nested and overlapping annotations", () => {
    const text = "Central bank raised the policy rate by 50 bps to curb inflation.";
    const sentenceAnn = makeAnn("sent", 0, text.length, "argument_quote");
    const nestedWord = makeAnn("word", 24, 35, "policy_concept"); // "policy rate"
    const overlapStat = makeAnn("stat", 30, 45, "data_stat"); // "rate by 50 bps"

    const segs = segmentParagraph(text, [sentenceAnn, nestedWord, overlapStat]);

    expect(segs.map((s) => [s.start, s.end, s.primaryAnnotation?.id])).toEqual([
      [0, 24, "sent"],
      [24, 30, "word"], // nestedWord span=11 < sentenceAnn span=64
      [30, 35, "word"], // nestedWord span=11 < overlapStat span=15
      [35, 45, "stat"], // overlapStat span=15 < sentenceAnn span=64
      [45, 64, "sent"],
    ]);
    expect(segs[2].annotations.map((a) => a.id)).toEqual(["word", "stat", "sent"]);
  });

  it("clamps out-of-bounds offsets and ignores empty annotations", () => {
    const text = "Short text.";
    const clamped = makeAnn("c1", -4, 999, "note");
    const invalid = makeAnn("empty", 5, 5, "vocabulary");
    const segs = segmentParagraph(text, [clamped, invalid]);

    expect(segs).toHaveLength(1);
    expect(segs[0].text).toBe(text);
    expect(segs[0].primaryAnnotation?.id).toBe("c1");
  });
});

describe("findWordBounds & findSentenceBounds", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("finds English word bounds and returns null on whitespace or punctuation", () => {
    const text = "Inflation rose 8.5% in 2026; don't ignore it.";
    expect(findWordBounds(text, 2, "en")).toEqual({ start: 0, end: 9, text: "Inflation" });
    expect(findWordBounds(text, 9, "en")).toBeNull(); // space
    expect(findWordBounds(text, 16, "en")).toEqual({ start: 15, end: 18, text: "8.5" });
    expect(findWordBounds(text, 32, "en")).toEqual({ start: 29, end: 34, text: "don't" });
    expect(findWordBounds(text, -1, "en")).toBeNull();
  });

  it("finds Bangla word bounds including vowel signs and conjuncts", () => {
    const text = "বাংলাদেশের অর্থনীতি ও মূল্যস্ফীতি নিয়ন্ত্রণ।";
    const w1 = findWordBounds(text, 4, "bn");
    expect(w1).toEqual({ start: 0, end: 10, text: "বাংলাদেশের" });

    const w2 = findWordBounds(text, 25, "bn");
    expect(w2).toEqual({ start: 22, end: 33, text: "মূল্যস্ফীতি" });

    // Bangla dari punctuation should not be treated as a word
    expect(findWordBounds(text, text.length - 1, "bn")).toBeNull();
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

    // Text node offsets
    expect(resolveParagraphOffset(p, t1, 0)).toBe(0);
    expect(resolveParagraphOffset(p, t1, 4)).toBe(4);
    expect(resolveParagraphOffset(p, t2, 0)).toBe(6);
    expect(resolveParagraphOffset(p, t2, 5)).toBe(11);
    expect(resolveParagraphOffset(p, t3, 1)).toBe(15);
    expect(resolveParagraphOffset(p, t3, 8)).toBe(22);

    // Element node offsets (child indices)
    expect(resolveParagraphOffset(p, p, 0)).toBe(0);
    expect(resolveParagraphOffset(p, p, 1)).toBe(6);
    expect(resolveParagraphOffset(p, p, 2)).toBe(14);
    expect(resolveParagraphOffset(p, p, 3)).toBe(22);

    // <mark> element child-index offsets
    expect(resolveParagraphOffset(p, mark, 0)).toBe(6);
    expect(resolveParagraphOffset(p, mark, 1)).toBe(14);
  });

  it("handles nested elements inside <mark> and rejects nodes outside paragraph", () => {
    const p = document.createElement("p");
    const mark = document.createElement("mark");
    const span = document.createElement("span");
    const innerText = document.createTextNode("core");
    span.appendChild(innerText);
    mark.appendChild(document.createTextNode("The "));
    mark.appendChild(span);
    p.appendChild(mark);
    p.appendChild(document.createTextNode(" thesis"));

    expect(resolveParagraphOffset(p, innerText, 2)).toBe(6);
    expect(resolveParagraphOffset(p, mark, 1)).toBe(4);
    expect(resolveParagraphOffset(p, mark, 2)).toBe(8);

    const outside = document.createTextNode("elsewhere");
    expect(resolveParagraphOffset(p, outside, 0)).toBeNull();
  });
});
