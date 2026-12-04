import type { EditorialAnnotation } from "./editorialTypes";

export type MarkdownBlockType =
  | "h1"
  | "h2"
  | "h3"
  | "quote"
  | "bullet"
  | "paragraph";

export interface InlineFormatSpan {
  start: number;
  end: number;
  text: string;
  bold: boolean;
  italic: boolean;
  code: boolean;
}

export interface ParsedMarkdownBlock {
  blockType: MarkdownBlockType;
  plainText: string;
  spans: InlineFormatSpan[];
}

export interface FormattedParagraphSegment {
  text: string;
  start: number;
  end: number;
  bold: boolean;
  italic: boolean;
  code: boolean;
  annotations: EditorialAnnotation[];
  primaryAnnotation: EditorialAnnotation | null;
}

const BLOCK_RULES: Array<{ type: MarkdownBlockType; re: RegExp }> = [
  { type: "h3", re: /^###\s+/ },
  { type: "h2", re: /^##\s+/ },
  { type: "h1", re: /^#\s+/ },
  { type: "quote", re: /^>\s+/ },
  { type: "bullet", re: /^[-*+]\s+/ },
];

const INLINE_RE =
  /\*\*\*([^\n*]+?)\*\*\*|\*\*([^\n*]+?)\*\*|__([^\n_]+?)__|\*([^\s*\n](?:[^\n*]*?[^\s*\n])?)\*|`([^\n`]+?)`/g;

/**
 * Parses a single stored editorial paragraph into a structural block type
 * and plain-text inline spans matching backend strip_markdown_block() 1:1.
 */
export function parseMarkdownBlock(raw: string): ParsedMarkdownBlock {
  if (!raw) {
    return { blockType: "paragraph", plainText: "", spans: [] };
  }

  let blockType: MarkdownBlockType = "paragraph";
  let content = raw;
  for (const rule of BLOCK_RULES) {
    const match = rule.re.exec(raw);
    if (match) {
      blockType = rule.type;
      content = raw.slice(match[0].length);
      break;
    }
  }

  const spans: InlineFormatSpan[] = [];
  const plainParts: string[] = [];
  let plainCursor = 0;
  let lastRawIndex = 0;

  INLINE_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = INLINE_RE.exec(content)) !== null) {
    if (m.index > lastRawIndex) {
      const literal = content.slice(lastRawIndex, m.index);
      plainParts.push(literal);
      spans.push({
        start: plainCursor,
        end: plainCursor + literal.length,
        text: literal,
        bold: false,
        italic: false,
        code: false,
      });
      plainCursor += literal.length;
    }

    const boldItalic = m[1];
    const boldStars = m[2];
    const boldUnderscores = m[3];
    const italicStar = m[4];
    const codeText = m[5];

    const tokenText =
      boldItalic ?? boldStars ?? boldUnderscores ?? italicStar ?? codeText ?? m[0];
    plainParts.push(tokenText);
    spans.push({
      start: plainCursor,
      end: plainCursor + tokenText.length,
      text: tokenText,
      bold: boldItalic !== undefined || boldStars !== undefined || boldUnderscores !== undefined,
      italic: boldItalic !== undefined || italicStar !== undefined,
      code: codeText !== undefined,
    });
    plainCursor += tokenText.length;
    lastRawIndex = m.index + m[0].length;
  }

  if (lastRawIndex < content.length) {
    const tail = content.slice(lastRawIndex);
    plainParts.push(tail);
    spans.push({
      start: plainCursor,
      end: plainCursor + tail.length,
      text: tail,
      bold: false,
      italic: false,
      code: false,
    });
  }

  return {
    blockType,
    plainText: plainParts.join(""),
    spans,
  };
}

/**
 * Merges Markdown inline format spans and user highlight annotations over
 * plainText coordinates so formatted blocks support full click/drag annotation.
 */
export function segmentFormattedParagraph(
  raw: string,
  annotations: EditorialAnnotation[]
): {
  blockType: MarkdownBlockType;
  plainText: string;
  segments: FormattedParagraphSegment[];
} {
  const { blockType, plainText, spans } = parseMarkdownBlock(raw);
  if (!plainText.length) {
    return { blockType, plainText: "", segments: [] };
  }

  const points = new Set<number>([0, plainText.length]);
  for (const span of spans) {
    points.add(span.start);
    points.add(span.end);
  }

  const validAnnotations: Array<{
    annotation: EditorialAnnotation;
    start: number;
    end: number;
    span: number;
  }> = [];

  for (const annotation of annotations) {
    const start = Math.max(0, Math.min(plainText.length, annotation.start_offset));
    const end = Math.max(0, Math.min(plainText.length, annotation.end_offset));
    if (end <= start) continue;
    points.add(start);
    points.add(end);
    validAnnotations.push({ annotation, start, end, span: end - start });
  }

  const sortedPoints = Array.from(points).sort((a, b) => a - b);
  const segments: FormattedParagraphSegment[] = [];

  for (let i = 0; i < sortedPoints.length - 1; i++) {
    const a = sortedPoints[i];
    const b = sortedPoints[i + 1];
    if (b <= a) continue;

    const activeSpan = spans.find((sp) => sp.start <= a && sp.end >= b);
    const covering = validAnnotations
      .filter((item) => item.start <= a && item.end >= b)
      .sort((x, y) => x.span - y.span)
      .map((item) => item.annotation);

    segments.push({
      text: plainText.slice(a, b),
      start: a,
      end: b,
      bold: activeSpan?.bold ?? false,
      italic: activeSpan?.italic ?? false,
      code: activeSpan?.code ?? false,
      annotations: covering,
      primaryAnnotation: covering[0] ?? null,
    });
  }

  return { blockType, plainText, segments };
}
