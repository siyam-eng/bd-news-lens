import { describe, expect, it } from "vitest";
import type { EditorialAnnotation } from "../src/lib/editorialTypes";
import {
  applyLinePrefixEdit,
  applyWrapFormatEdit,
  deriveEditorialMetrics,
  isBoilerplateParagraph,
  normalizeEditorialParagraph,
  parseMarkdownBlock,
  segmentFormattedParagraph,
  splitIntoEditorialParagraphs,
} from "../src/lib/editorialText";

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

describe("parseMarkdownBlock", () => {
  it("parses h1-h3, quotes, bullets, bold, italic, code, and preserves snake_case", () => {
    const h1 = parseMarkdownBlock("# Headline **One**");
    expect(h1.blockType).toBe("h1");
    expect(h1.plainText).toBe("Headline One");

    const h2 = parseMarkdownBlock("## **Banking** Reform & `snake_case`");
    expect(h2.blockType).toBe("h2");
    expect(h2.plainText).toBe("Banking Reform & snake_case");
    expect(h2.spans.find((s) => s.text === "Banking")?.bold).toBe(true);
    expect(h2.spans.find((s) => s.text === "snake_case")?.code).toBe(true);

    const h3 = parseMarkdownBlock("### __Subheading__ & *a*");
    expect(h3.blockType).toBe("h3");
    expect(h3.plainText).toBe("Subheading & a");
    expect(h3.spans.find((s) => s.text === "Subheading")?.bold).toBe(true);
    expect(h3.spans.find((s) => s.text === "a")?.italic).toBe(true);

    const quote = parseMarkdownBlock("> ***Urgent*** *fiscal* steps");
    expect(quote.blockType).toBe("quote");
    expect(quote.plainText).toBe("Urgent fiscal steps");
    expect(quote.spans[0]).toMatchObject({ text: "Urgent", bold: true, italic: true });
    expect(quote.spans[2]).toMatchObject({ text: "fiscal", bold: false, italic: true });

    expect(parseMarkdownBlock("- Dash bullet").blockType).toBe("bullet");
    expect(parseMarkdownBlock("* Star bullet").blockType).toBe("bullet");
    expect(parseMarkdownBlock("+ Plus bullet").blockType).toBe("bullet");
  });

  it("handles edge cases: empty string, prefix-only, #### headings, spaces in stars, Bangla", () => {
    expect(parseMarkdownBlock("")).toEqual({
      blockType: "paragraph",
      plainText: "",
      spans: [],
    });
    expect(parseMarkdownBlock("# ")).toEqual({
      blockType: "h1",
      plainText: "",
      spans: [],
    });
    expect(parseMarkdownBlock("#### Four hashes")).toEqual({
      blockType: "paragraph",
      plainText: "#### Four hashes",
      spans: [
        {
          start: 0,
          end: 16,
          text: "#### Four hashes",
          bold: false,
          italic: false,
          code: false,
        },
      ],
    });
    const nonItalic = parseMarkdownBlock("Not * italic * text");
    expect(nonItalic.plainText).toBe("Not * italic * text");
    expect(nonItalic.spans.every((s) => !s.italic)).toBe(true);

    const bn = parseMarkdownBlock("> **মূল্যস্ফীতি** নিয়ন্ত্রণে পদক্ষেপ");
    expect(bn.blockType).toBe("quote");
    expect(bn.plainText).toBe("মূল্যস্ফীতি নিয়ন্ত্রণে পদক্ষেপ");
    expect(bn.spans[0]).toMatchObject({ text: "মূল্যস্ফীতি", bold: true });
  });
});

describe("segmentFormattedParagraph", () => {
  it("returns empty segments for empty or prefix-only blocks", () => {
    expect(segmentFormattedParagraph("", [makeAnn({ start_offset: 0, end_offset: 4 })])).toEqual({
      blockType: "paragraph",
      plainText: "",
      segments: [],
    });
    expect(segmentFormattedParagraph("## ", [makeAnn({ start_offset: 0, end_offset: 2 })])).toEqual({
      blockType: "h2",
      plainText: "",
      segments: [],
    });
  });

  it("handles adjacent spans, nested shortest-span tie-breaking, clamping, and empty filtering", () => {
    const raw = "Central bank raised the **policy rate** by `50 bps` to curb inflation.";
    const plain = parseMarkdownBlock(raw).plainText;
    const sentenceAnn = makeAnn({
      id: "sent",
      start_offset: 0,
      end_offset: plain.length,
      note_type: "argument_quote",
    });
    const policyWord = makeAnn({
      id: "word",
      start_offset: 24,
      end_offset: 35,
      note_type: "policy_concept",
    });
    const overlapStat = makeAnn({
      id: "stat",
      start_offset: 30,
      end_offset: 45,
      note_type: "data_stat",
    });
    const invalidEmpty = makeAnn({ id: "empty", start_offset: 5, end_offset: 5 });
    const inverted = makeAnn({ id: "inv", start_offset: 10, end_offset: 8 });
    const clampedEnd = makeAnn({ id: "tail", start_offset: 54, end_offset: 999 });

    const { segments } = segmentFormattedParagraph(raw, [
      sentenceAnn,
      policyWord,
      overlapStat,
      invalidEmpty,
      inverted,
      clampedEnd,
    ]);

    // Segments partition [0, plain.length) contiguously with strictly increasing unique starts
    expect(segments[0].start).toBe(0);
    expect(segments[segments.length - 1].end).toBe(plain.length);
    for (let i = 1; i < segments.length; i++) {
      expect(segments[i].start).toBe(segments[i - 1].end);
    }

    // Inside "policy" [24, 30): bold=true and shortest-span "word" wins over "sent"
    const segPolicy = segments.find((s) => s.start === 24 && s.end === 30);
    expect(segPolicy).toMatchObject({
      text: "policy",
      bold: true,
      primaryAnnotation: { id: "word" },
    });

    // Inside " rate" [30, 35): bold=true, covered by [word, stat, sent] in ascending span order
    const segRate = segments.find((s) => s.start === 30 && s.end === 35);
    expect(segRate?.annotations.map((a) => a.id)).toEqual(["word", "stat", "sent"]);
    expect(segRate?.primaryAnnotation?.id).toBe("word");

    // Inside "50 bps" [39, 45): code=true and stat wins over sent
    const segCode = segments.find((s) => s.start === 39 && s.end === 45);
    expect(segCode).toMatchObject({
      text: "50 bps",
      code: true,
      primaryAnnotation: { id: "stat" },
    });

    // Tail [54, 64) "inflation." clamped cleanly and shorter than sent
    const segTail = segments.find((s) => s.start === 54);
    expect(segTail?.primaryAnnotation?.id).toBe("tail");
  });

  it("interleaves inline bold/italic/code formatting with highlights over plainText offsets", () => {
    const raw = "Bangladesh raised **policy rates** sharply.";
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

describe("normalizeEditorialParagraph, isBoilerplateParagraph, splitIntoEditorialParagraphs", () => {
  it("normalizes HTML entities, NFC, strips astral/control chars, and keeps ZWJ/ZWNJ", () => {
    const raw =
      "Bangladesh &amp; IMF&#39;s &mdash; \u200bবাংলাদেশ\u200dের র\u200c্যাংকিং 🚀 \u{1d40c}\u00ad \u0327e\u0301\t\n  growth &nbsp;";
    const cleaned = normalizeEditorialParagraph(raw);
    expect(cleaned).toBe("Bangladesh & IMF's — বাংলাদেশ\u200dের র\u200c্যাংকিং \u0327é growth");
    expect(cleaned).not.toContain("🚀");
    expect(cleaned).not.toContain("\u200b");
    expect(cleaned).not.toContain("\u00ad");
    expect(cleaned).toContain("\u200d");
    expect(cleaned).toContain("\u200c");

    expect(normalizeEditorialParagraph(null)).toBe("");
    expect(normalizeEditorialParagraph(undefined)).toBe("");
    expect(normalizeEditorialParagraph("&#147;Quote&#148; &#150; dash &#151; em &#0; &#99999999;")).toBe(
      "“Quote” – dash — em \ufffd \ufffd"
    );

    // HTML4 / Latin-1 / Greek / editorial entities and HTML5 semicolon-less refs
    expect(normalizeEditorialParagraph("Caf&eacute; &amp; r&eacute;sum&eacute;")).toBe(
      "Café & résumé"
    );
    expect(normalizeEditorialParagraph("&amp &lt &gt &nbsp &copy &#39 &#x2014")).toBe(
      "& < > © ' —"
    );
    expect(
      normalizeEditorialParagraph(
        "&eacute; &uuml; &ouml; &iacute; &ntilde; &ccedil; &szlig; &alpha; &beta; &dagger; &permil; &lrm; &rlm; &sup2; &sup3; &ordm; &iquest; &iexcl; &Agrave; &OElig; &oelig;"
      )
    ).toBe("é ü ö í ñ ç ß α β † ‰ ² ³ º ¿ ¡ À Œ œ");
  });

  it("filters exact, prefix, and pipe-delimited navigation boilerplate", () => {
    expect(isBoilerplateParagraph("Advertisement")).toBe(true);
    expect(isBoilerplateParagraph("**Read more**")).toBe(true);
    expect(isBoilerplateParagraph("Share this article on Facebook")).toBe(true);
    expect(isBoilerplateParagraph("Home | Opinion | Editorial")).toBe(true);
    expect(isBoilerplateParagraph(`A | B | C ${"x".repeat(120)}`)).toBe(false);
    // Exact Python Unicode \b regex parity for ASCII and Bangla
    expect(isBoilerplateParagraph("Topics: Economy and Finance")).toBe(false);
    expect(isBoilerplateParagraph("Topics:Economy")).toBe(true);
    expect(isBoilerplateParagraph("Topics:বাংলাদেশ")).toBe(true);
    expect(isBoilerplateParagraph("Tags:অর্থনীতি")).toBe(true);
    expect(isBoilerplateParagraph("Tags: BCS")).toBe(false);
    expect(isBoilerplateParagraph("Share thisবাংলাদেশ")).toBe(false);
    expect(isBoilerplateParagraph("Copyright ©২০২৬")).toBe(true);
    expect(isBoilerplateParagraph("Copyright © ২০২৬")).toBe(false);
  });

  it("splits paragraphs with CRLF normalization and single-newline fallback", () => {
    const singleNewlineBody =
      "Share this article on Facebook\r\n" +
      "First substantive policy paragraph on Bangladesh LDC graduation.\r" +
      "Follow us on Twitter\n" +
      "Second substantive paragraph examining export diversification and RMG.\n" +
      "Read more: Related story";
    expect(splitIntoEditorialParagraphs(singleNewlineBody)).toEqual([
      "First substantive policy paragraph on Bangladesh LDC graduation.",
      "Second substantive paragraph examining export diversification and RMG.",
    ]);

    expect(
      splitIntoEditorialParagraphs(
        "Topics:বাংলাদেশ\n\nTags:অর্থনীতি\n\nShare thisবাংলাদেশ"
      )
    ).toEqual(["Share thisবাংলাদেশ"]);

    expect(splitIntoEditorialParagraphs("A\n\ufeff\nB\n\nC")).toEqual(["A B", "C"]);
  });
});

describe("deriveEditorialMetrics & inline text edit transforms", () => {
  it("computes word count, banker's rounded reading time, and 260-char summary without ellipsis", () => {
    const short = deriveEditorialMetrics([
      "## **Banking** Reform",
      "First paragraph with `snake_case` and <b>inline</b> tag.",
    ]);
    expect(short).toEqual({
      plainParagraphs: ["Banking Reform", "First paragraph with snake_case and <b>inline</b> tag."],
      wordCount: 9,
      readingTimeMin: 1,
      summary: "Banking Reform First paragraph with snake_case and inline tag.",
    });

    // Banker's rounding (round-half-to-even): 550/220=2.5 -> 2, 990/220=4.5 -> 4
    expect(deriveEditorialMetrics([Array(550).fill("word").join(" ")]).readingTimeMin).toBe(2);
    expect(deriveEditorialMetrics([Array(990).fill("word").join(" ")]).readingTimeMin).toBe(4);
    expect(deriveEditorialMetrics([""]).wordCount).toBe(0);

    const long = deriveEditorialMetrics([
      `First paragraph ${Array(30).fill("alpha").join(" ")} beta,`,
      `Second paragraph ${Array(30).fill("gamma").join(" ")} delta; trailing`,
    ]);
    expect(long.summary).toBe(
      "First paragraph alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha alpha beta, Second paragraph gamma gamma gamma gamma gamma gamma"
    );
    expect(long.summary.endsWith("...")).toBe(false);
    expect(long.summary.length).toBeLessThanOrEqual(260);
  });

  it("computes pure wrap and line-prefix edit transforms cleanly", () => {
    expect(applyWrapFormatEdit("Focus on policy", 9, 15, "**")).toEqual({
      value: "Focus on **policy**",
      replaceStart: 9,
      replaceEnd: 15,
      replacement: "**policy**",
      nextSelStart: 11,
      nextSelEnd: 17,
    });
    // Empty selection inserts placeholder "text"
    expect(applyWrapFormatEdit("Hello ", 6, 6, "*")).toEqual({
      value: "Hello *text*",
      replaceStart: 6,
      replaceEnd: 6,
      replacement: "*text*",
      nextSelStart: 7,
      nextSelEnd: 11,
    });

    // Toggle line prefix on and off while preserving caret position
    const added = applyLinePrefixEdit("First heading\n\nSecond", 0, "# ");
    expect(added).toEqual({
      value: "# First heading\n\nSecond",
      replaceStart: 0,
      replaceEnd: 13,
      replacement: "# First heading",
      nextSelStart: 2,
      nextSelEnd: 2,
    });
    const removed = applyLinePrefixEdit(added.value, 5, "# ");
    expect(removed).toEqual({
      value: "First heading\n\nSecond",
      replaceStart: 0,
      replaceEnd: 15,
      replacement: "First heading",
      nextSelStart: 3,
      nextSelEnd: 3,
    });
    // Switching H1 to H2 replaces existing prefix rather than stacking
    const switched = applyLinePrefixEdit("# Title", 4, "## ");
    expect(switched.value).toBe("## Title");
  });
});

describe("backend extractor & normalizer 1:1 parity", () => {
  it("matches backend strip_markdown_block() across headings, quotes, bullets, and inline spans", () => {
    const vectors: Array<[string, string]> = [
      ["# Heading **One**", "Heading One"],
      ["## Key **Policy** & *Monetary* `snake_case` Findings", "Key Policy & Monetary snake_case Findings"],
      ["### Subheading __Under__", "Subheading Under"],
      ["> ***Urgent*** reform needed", "Urgent reform needed"],
      ["- Bullet item *one*", "Bullet item one"],
      ["* Star bullet item", "Star bullet item"],
      ["+ Plus bullet item", "Plus bullet item"],
      ["#### Four hashes stay plain", "#### Four hashes stay plain"],
      ["Not * italic * spaces but *a* single char", "Not * italic * spaces but a single char"],
    ];
    for (const [raw, expectedPlain] of vectors) {
      expect(parseMarkdownBlock(raw).plainText).toBe(expectedPlain);
    }
  });

  it("matches backend split_into_paragraphs() across multi-block, entity, astral, and boilerplate inputs", () => {
    const raw =
      "## Heading &amp; **Reform**\n\n" +
      "Home | News | Opinion | Sports\n\n" +
      "Topics\n\n" +
      "> ***Urgent*** *fiscal* &nbsp; steps 🚀\n\n" +
      "Share this on LinkedIn\n\n" +
      "All rights reserved by the publisher.";

    expect(splitIntoEditorialParagraphs(raw)).toEqual([
      "## Heading & **Reform**",
      "> ***Urgent*** *fiscal* steps",
    ]);
    expect(splitIntoEditorialParagraphs("Advertisement")).toEqual([]);
    expect(normalizeEditorialParagraph("Cafe\u0301 &amp; re\u0301sume\u0301 &#x2013; policy")).toBe(
      "Café & résumé – policy"
    );
  });
});
