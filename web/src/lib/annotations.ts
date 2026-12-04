import type { EditorialAnnotation, EditorialLanguage } from "./editorialTypes";

export interface ParagraphSegment {
  text: string;
  start: number;
  end: number;
  annotations: EditorialAnnotation[];
  primaryAnnotation: EditorialAnnotation | null;
}

export interface TextBounds {
  start: number;
  end: number;
  text: string;
}

interface ClampedAnnotation {
  annotation: EditorialAnnotation;
  start: number;
  end: number;
  span: number;
}

/**
 * Splits a paragraph into non-overlapping segments using a sweep-line over
 * annotation boundaries. When annotations overlap or nest, the shortest-span
 * annotation wins as primaryAnnotation so word highlights inside sentence
 * highlights remain distinct and clickable.
 */
export function segmentParagraph(
  text: string,
  annotations: EditorialAnnotation[]
): ParagraphSegment[] {
  if (!text.length) return [];

  const points = new Set<number>([0, text.length]);
  const valid: ClampedAnnotation[] = [];

  for (const annotation of annotations) {
    const start = Math.max(0, Math.min(text.length, annotation.start_offset));
    const end = Math.max(0, Math.min(text.length, annotation.end_offset));
    if (end <= start) continue;
    points.add(start);
    points.add(end);
    valid.push({ annotation, start, end, span: end - start });
  }

  const sortedPoints = Array.from(points).sort((a, b) => a - b);
  const segments: ParagraphSegment[] = [];

  for (let i = 0; i < sortedPoints.length - 1; i++) {
    const a = sortedPoints[i];
    const b = sortedPoints[i + 1];
    if (b <= a) continue;

    const covering = valid
      .filter((item) => item.start <= a && item.end >= b)
      .sort((x, y) => x.span - y.span)
      .map((item) => item.annotation);

    segments.push({
      text: text.slice(a, b),
      start: a,
      end: b,
      annotations: covering,
      primaryAnnotation: covering[0] ?? null,
    });
  }

  return segments;
}

function hasIntlSegmenter(): boolean {
  return typeof Intl !== "undefined" && typeof Intl.Segmenter === "function";
}

function normalizeLookupOffset(text: string, offset: number): number | null {
  if (!text.length || offset < 0 || offset > text.length) {
    return null;
  }
  return offset === text.length ? text.length - 1 : offset;
}

const WORD_FALLBACK_RE =
  /\d+(?:\.\d+)+|[\p{L}\p{N}\p{M}\u200c\u200d]+(?:[-'’][\p{L}\p{N}\p{M}\u200c\u200d]+)*/gu;

/**
 * Finds word bounds containing the given character offset using Intl.Segmenter
 * when available, with a Unicode regex fallback covering Latin and Bangla text.
 */
export function findWordBounds(
  text: string,
  offset: number,
  lang: EditorialLanguage = "en"
): TextBounds | null {
  const idx = normalizeLookupOffset(text, offset);
  if (idx === null) return null;

  if (hasIntlSegmenter()) {
    const segmenter = new Intl.Segmenter(lang, { granularity: "word" });
    for (const seg of segmenter.segment(text)) {
      const start = seg.index;
      const end = start + seg.segment.length;
      if (idx >= start && idx < end) {
        if (!seg.isWordLike) return null;
        return { start, end, text: seg.segment };
      }
    }
    return null;
  }

  WORD_FALLBACK_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = WORD_FALLBACK_RE.exec(text)) !== null) {
    const start = match.index;
    const end = start + match[0].length;
    if (idx >= start && idx < end) {
      return { start, end, text: match[0] };
    }
  }
  return null;
}

const SENTENCE_FALLBACK_RE = /[^.!?।]+(?:[.!?।]+|$)/g;

function trimSegmentBounds(text: string, rawStart: number, rawEnd: number): TextBounds | null {
  const slice = text.slice(rawStart, rawEnd);
  const leading = slice.length - slice.trimStart().length;
  const trailing = slice.length - slice.trimEnd().length;
  const start = rawStart + leading;
  const end = rawEnd - trailing;
  if (end <= start) return null;
  return { start, end, text: text.slice(start, end) };
}

/**
 * Finds trimmed sentence bounds containing the given character offset using
 * Intl.Segmenter when available, with a regex fallback splitting on [.!?।]+.
 */
export function findSentenceBounds(
  text: string,
  offset: number,
  lang: EditorialLanguage = "en"
): TextBounds | null {
  const idx = normalizeLookupOffset(text, offset);
  if (idx === null) return null;

  if (hasIntlSegmenter()) {
    const segmenter = new Intl.Segmenter(lang, { granularity: "sentence" });
    for (const seg of segmenter.segment(text)) {
      const rawStart = seg.index;
      const rawEnd = rawStart + seg.segment.length;
      if (idx >= rawStart && idx < rawEnd) {
        return trimSegmentBounds(text, rawStart, rawEnd);
      }
    }
    return null;
  }

  SENTENCE_FALLBACK_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = SENTENCE_FALLBACK_RE.exec(text)) !== null) {
    const rawStart = match.index;
    const rawEnd = rawStart + match[0].length;
    if (idx >= rawStart && idx < rawEnd) {
      return trimSegmentBounds(text, rawStart, rawEnd);
    }
  }
  return null;
}

function isTextBeforeBoundary(
  textNode: Node,
  targetNode: Node,
  boundaryChild: Node | null
): boolean {
  if (boundaryChild) {
    if (boundaryChild === textNode || boundaryChild.contains(textNode)) {
      return false;
    }
    return (
      (textNode.compareDocumentPosition(boundaryChild) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0
    );
  }
  return (
    targetNode.contains(textNode) ||
    (textNode.compareDocumentPosition(targetNode) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0
  );
}

/**
 * Converts a DOM caret or Selection endpoint (either a Text node with character
 * offset or an Element node such as paragraphEl or <mark> with child index)
 * into an exact character offset relative to paragraphEl's text content.
 */
export function resolveParagraphOffset(
  paragraphEl: HTMLElement,
  targetNode: Node,
  targetOffset: number
): number | null {
  if (!paragraphEl.contains(targetNode)) {
    return null;
  }

  const walker = document.createTreeWalker(paragraphEl, NodeFilter.SHOW_TEXT);
  let total = 0;

  if (targetNode.nodeType === Node.TEXT_NODE) {
    let current = walker.nextNode();
    while (current) {
      const len = current.nodeValue?.length ?? 0;
      if (current === targetNode) {
        return total + Math.max(0, Math.min(targetOffset, len));
      }
      total += len;
      current = walker.nextNode();
    }
    return null;
  }

  const clampedChildOffset = Math.max(0, Math.min(targetOffset, targetNode.childNodes.length));
  const boundaryChild =
    clampedChildOffset < targetNode.childNodes.length
      ? targetNode.childNodes[clampedChildOffset]
      : null;

  let current = walker.nextNode();
  while (current) {
    if (!isTextBeforeBoundary(current, targetNode, boundaryChild)) {
      break;
    }
    total += current.nodeValue?.length ?? 0;
    current = walker.nextNode();
  }

  return total;
}
