import { describe, expect, it } from "vitest";
import type { EditorialAnnotation } from "../src/lib/editorialTypes";
import { parseMarkdownBlock, segmentFormattedParagraph } from "../src/lib/markdown";

function makeAnn(overrides: Partial<EditorialAnnotation>): EditorialAnnotation {
  return {
    id: "ann_1",
    article_id: "art_1",
    paragraph_index: 0,
    start_offset: 0,
    end_offset: 1,
    quote_text: "",
    note_type: "vocabulary",
    theme_id: null,
    note_body: "",
    created_at: "2026-12-04T00:00:00Z",
    updated_at: "2026-12-04T00:00:00Z",
    ...overrides,
  };
}

describe("markdown parser and annotation segmentation", () => {
  it("parses headings, quotes, bullets, bold, italic, code, and preserves snake_case", () => {
    const h2 = parseMarkdownBlock("## **Banking** Reform & `snake_case`");
    expect(h2.blockType).toBe("h2");
    expect(h2.plainText).toBe("Banking Reform & snake_case");
    expect(h2.spans.find((s) => s.text === "Banking")?.bold).toBe(true);
    expect(h2.spans.find((s) => s.text === "snake_case")?.code).toBe(true);

    const quote = parseMarkdownBlock("> ***Urgent*** *fiscal* steps");
    expect(quote.blockType).toBe("quote");
    expect(quote.plainText).toBe("Urgent fiscal steps");
    expect(quote.spans[0]).toMatchObject({ text: "Urgent", bold: true, italic: true });
    expect(quote.spans[2]).toMatchObject({ text: "fiscal", bold: false, italic: true });

    const bullet = parseMarkdownBlock("- Regular bullet item");
    expect(bullet.blockType).toBe("bullet");
    expect(bullet.plainText).toBe("Regular bullet item");
  });

  it("merges inline markdown spans and annotation highlights over plainText offsets", () => {
    const raw = "Bangladesh raised **policy rates** sharply.";
    // plainText: "Bangladesh raised policy rates sharply."
    // "policy" is at [18, 24) inside bold span [18, 30)
    const { blockType, plainText, segments } = segmentFormattedParagraph(raw, [
      makeAnn({ start_offset: 18, end_offset: 24, quote_text: "policy" }),
    ]);
    expect(blockType).toBe("paragraph");
    expect(plainText).toBe("Bangladesh raised policy rates sharply.");
    expect(segments.map((s) => s.text)).toEqual([
      "Bangladesh raised ",
      "policy",
      " rates",
      " sharply.",
    ]);
    expect(segments[1]).toMatchObject({ bold: true, primaryAnnotation: { id: "ann_1" } });
    expect(segments[2]).toMatchObject({ bold: true, primaryAnnotation: null });
  });
});
