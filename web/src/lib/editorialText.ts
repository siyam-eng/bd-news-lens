import type { AnchorRect, EditorialAnnotation, EditorialLanguage } from "./editorialTypes";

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

export interface SegmentedParagraph {
  blockType: MarkdownBlockType;
  plainText: string;
  segments: FormattedParagraphSegment[];
}

export interface TextBounds {
  start: number;
  end: number;
  text: string;
}

export interface EditorialMetrics {
  plainParagraphs: string[];
  wordCount: number;
  readingTimeMin: number;
  summary: string;
}

export interface TextEditResult {
  value: string;
  replaceStart: number;
  replaceEnd: number;
  replacement: string;
  nextSelStart: number;
  nextSelEnd: number;
}

const BLOCK_RULES: Array<{ type: MarkdownBlockType; re: RegExp }> = [
  { type: "h3", re: /^###\s+/ },
  { type: "h2", re: /^##\s+/ },
  { type: "h1", re: /^#\s+/ },
  { type: "quote", re: /^>\s+/ },
  { type: "bullet", re: /^[-*+]\s+/ },
];

const MD_BLOCK_PREFIX_RE = /^(?:###\s+|##\s+|#\s+|>\s+|[-*+]\s+)/;

const INLINE_RE =
  /\*\*\*([^\n*]+?)\*\*\*|\*\*([^\n*]+?)\*\*|__([^\n_]+?)__|\*([^\s*\n](?:[^\n*]*?[^\s*\n])?)\*|`([^\n`]+?)`/g;

const HTML_TAG_RE = /<[a-zA-Z!/][^>]*>/g;
const HTML_ENTITY_RE =
  /&(?:#(\d+);?|#[xX]([0-9a-fA-F]+);?|([a-zA-Z][a-zA-Z0-9]*);|([a-zA-Z][a-zA-Z0-9]*)(?![a-zA-Z0-9]))/g;

const NAMED_HTML_ENTITIES: Record<string, string> = {
  AElig: "\u00c6",
  AMP: "&",
  Aacute: "\u00c1",
  Acirc: "\u00c2",
  Agrave: "\u00c0",
  Alpha: "\u0391",
  Aring: "\u00c5",
  Atilde: "\u00c3",
  Auml: "\u00c4",
  Beta: "\u0392",
  COPY: "\u00a9",
  Ccedil: "\u00c7",
  Chi: "\u03a7",
  Dagger: "\u2021",
  Delta: "\u0394",
  ETH: "\u00d0",
  Eacute: "\u00c9",
  Ecirc: "\u00ca",
  Egrave: "\u00c8",
  Epsilon: "\u0395",
  Eta: "\u0397",
  Euml: "\u00cb",
  GT: ">",
  Gamma: "\u0393",
  Iacute: "\u00cd",
  Icirc: "\u00ce",
  Igrave: "\u00cc",
  Iota: "\u0399",
  Iuml: "\u00cf",
  Kappa: "\u039a",
  LT: "<",
  Lambda: "\u039b",
  Mu: "\u039c",
  Ntilde: "\u00d1",
  Nu: "\u039d",
  OElig: "\u0152",
  Oacute: "\u00d3",
  Ocirc: "\u00d4",
  Ograve: "\u00d2",
  Omega: "\u03a9",
  Omicron: "\u039f",
  Oslash: "\u00d8",
  Otilde: "\u00d5",
  Ouml: "\u00d6",
  Phi: "\u03a6",
  Pi: "\u03a0",
  Prime: "\u2033",
  Psi: "\u03a8",
  QUOT: '"',
  REG: "\u00ae",
  Rho: "\u03a1",
  Scaron: "\u0160",
  Sigma: "\u03a3",
  THORN: "\u00de",
  Tau: "\u03a4",
  Theta: "\u0398",
  Uacute: "\u00da",
  Ucirc: "\u00db",
  Ugrave: "\u00d9",
  Upsilon: "\u03a5",
  Uuml: "\u00dc",
  Xi: "\u039e",
  Yacute: "\u00dd",
  Yuml: "\u0178",
  Zeta: "\u0396",
  aacute: "\u00e1",
  acirc: "\u00e2",
  acute: "\u00b4",
  aelig: "\u00e6",
  agrave: "\u00e0",
  alefsym: "\u2135",
  alpha: "\u03b1",
  amp: "&",
  and: "\u2227",
  ang: "\u2220",
  apos: "'",
  aring: "\u00e5",
  asymp: "\u2248",
  atilde: "\u00e3",
  auml: "\u00e4",
  bdquo: "\u201e",
  beta: "\u03b2",
  brvbar: "\u00a6",
  bull: "\u2022",
  cap: "\u2229",
  ccedil: "\u00e7",
  cedil: "\u00b8",
  cent: "\u00a2",
  chi: "\u03c7",
  circ: "\u02c6",
  clubs: "\u2663",
  cong: "\u2245",
  copy: "\u00a9",
  crarr: "\u21b5",
  cup: "\u222a",
  curren: "\u00a4",
  dArr: "\u21d3",
  dagger: "\u2020",
  darr: "\u2193",
  deg: "\u00b0",
  delta: "\u03b4",
  diams: "\u2666",
  divide: "\u00f7",
  eacute: "\u00e9",
  ecirc: "\u00ea",
  egrave: "\u00e8",
  empty: "\u2205",
  emsp: "\u2003",
  ensp: "\u2002",
  epsilon: "\u03b5",
  equiv: "\u2261",
  eta: "\u03b7",
  eth: "\u00f0",
  euml: "\u00eb",
  euro: "\u20ac",
  exist: "\u2203",
  fnof: "\u0192",
  forall: "\u2200",
  frac12: "\u00bd",
  frac14: "\u00bc",
  frac34: "\u00be",
  frasl: "\u2044",
  gamma: "\u03b3",
  ge: "\u2265",
  gt: ">",
  hArr: "\u21d4",
  harr: "\u2194",
  hearts: "\u2665",
  hellip: "\u2026",
  iacute: "\u00ed",
  icirc: "\u00ee",
  iexcl: "\u00a1",
  igrave: "\u00ec",
  image: "\u2111",
  infin: "\u221e",
  int: "\u222b",
  iota: "\u03b9",
  iquest: "\u00bf",
  isin: "\u2208",
  iuml: "\u00ef",
  kappa: "\u03ba",
  lArr: "\u21d0",
  lambda: "\u03bb",
  lang: "\u2329",
  laquo: "\u00ab",
  larr: "\u2190",
  lceil: "\u2308",
  ldquo: "\u201c",
  le: "\u2264",
  lfloor: "\u230a",
  lowast: "\u2217",
  loz: "\u25ca",
  lrm: "\u200e",
  lsaquo: "\u2039",
  lsquo: "\u2018",
  lt: "<",
  macr: "\u00af",
  mdash: "\u2014",
  micro: "\u00b5",
  middot: "\u00b7",
  minus: "\u2212",
  mu: "\u03bc",
  nabla: "\u2207",
  nbsp: "\u00a0",
  ndash: "\u2013",
  ne: "\u2260",
  ni: "\u220b",
  not: "\u00ac",
  notin: "\u2209",
  nsub: "\u2284",
  ntilde: "\u00f1",
  nu: "\u03bd",
  oacute: "\u00f3",
  ocirc: "\u00f4",
  oelig: "\u0153",
  ograve: "\u00f2",
  oline: "\u203e",
  omega: "\u03c9",
  omicron: "\u03bf",
  oplus: "\u2295",
  or: "\u2228",
  ordf: "\u00aa",
  ordm: "\u00ba",
  oslash: "\u00f8",
  otilde: "\u00f5",
  otimes: "\u2297",
  ouml: "\u00f6",
  para: "\u00b6",
  part: "\u2202",
  permil: "\u2030",
  perp: "\u22a5",
  phi: "\u03c6",
  pi: "\u03c0",
  piv: "\u03d6",
  plusmn: "\u00b1",
  pound: "\u00a3",
  prime: "\u2032",
  prod: "\u220f",
  prop: "\u221d",
  psi: "\u03c8",
  quot: '"',
  rArr: "\u21d2",
  radic: "\u221a",
  rang: "\u232a",
  raquo: "\u00bb",
  rarr: "\u2192",
  rceil: "\u2309",
  rdquo: "\u201d",
  real: "\u211c",
  reg: "\u00ae",
  rfloor: "\u230b",
  rho: "\u03c1",
  rlm: "\u200f",
  rsaquo: "\u203a",
  rsquo: "\u2019",
  sbquo: "\u201a",
  scaron: "\u0161",
  sdot: "\u22c5",
  sect: "\u00a7",
  shy: "\u00ad",
  sigma: "\u03c3",
  sigmaf: "\u03c2",
  sim: "\u223c",
  spades: "\u2660",
  sub: "\u2282",
  sube: "\u2286",
  sum: "\u2211",
  sup: "\u2283",
  sup1: "\u00b9",
  sup2: "\u00b2",
  sup3: "\u00b3",
  supe: "\u2287",
  szlig: "\u00df",
  tau: "\u03c4",
  there4: "\u2234",
  theta: "\u03b8",
  thetasym: "\u03d1",
  thinsp: "\u2009",
  thorn: "\u00fe",
  tilde: "\u02dc",
  times: "\u00d7",
  trade: "\u2122",
  uArr: "\u21d1",
  uacute: "\u00fa",
  uarr: "\u2191",
  ucirc: "\u00fb",
  ugrave: "\u00f9",
  uml: "\u00a8",
  upsih: "\u03d2",
  upsilon: "\u03c5",
  uuml: "\u00fc",
  weierp: "\u2118",
  xi: "\u03be",
  yacute: "\u00fd",
  yen: "\u00a5",
  yuml: "\u00ff",
  zeta: "\u03b6",
  zwj: "\u200d",
  zwnj: "\u200c",
};

const LEGACY_SEMICOLONLESS_ENTITIES = new Set([
  "AElig",
  "AMP",
  "Aacute",
  "Acirc",
  "Agrave",
  "Aring",
  "Atilde",
  "Auml",
  "COPY",
  "Ccedil",
  "ETH",
  "Eacute",
  "Ecirc",
  "Egrave",
  "Euml",
  "GT",
  "Iacute",
  "Icirc",
  "Igrave",
  "Iuml",
  "LT",
  "Ntilde",
  "Oacute",
  "Ocirc",
  "Ograve",
  "Oslash",
  "Otilde",
  "Ouml",
  "QUOT",
  "REG",
  "THORN",
  "Uacute",
  "Ucirc",
  "Ugrave",
  "Uuml",
  "Yacute",
  "aacute",
  "acirc",
  "acute",
  "aelig",
  "agrave",
  "amp",
  "aring",
  "atilde",
  "auml",
  "brvbar",
  "ccedil",
  "cedil",
  "cent",
  "copy",
  "curren",
  "deg",
  "divide",
  "eacute",
  "ecirc",
  "egrave",
  "eth",
  "euml",
  "frac12",
  "frac14",
  "frac34",
  "gt",
  "iacute",
  "icirc",
  "iexcl",
  "igrave",
  "iquest",
  "iuml",
  "laquo",
  "lt",
  "macr",
  "micro",
  "middot",
  "nbsp",
  "not",
  "ntilde",
  "oacute",
  "ocirc",
  "ograve",
  "ordf",
  "ordm",
  "oslash",
  "otilde",
  "ouml",
  "para",
  "plusmn",
  "pound",
  "quot",
  "raquo",
  "reg",
  "sect",
  "shy",
  "sup1",
  "sup2",
  "sup3",
  "szlig",
  "thorn",
  "times",
  "uacute",
  "ucirc",
  "ugrave",
  "uml",
  "uuml",
  "yacute",
  "yen",
  "yuml",
]);

const HTML5_C1_REPLACEMENTS: Record<number, string> = {
  0x80: "\u20ac",
  0x82: "\u201a",
  0x83: "\u0192",
  0x84: "\u201e",
  0x85: "\u2026",
  0x86: "\u2020",
  0x87: "\u2021",
  0x88: "\u02c6",
  0x89: "\u2030",
  0x8a: "\u0160",
  0x8b: "\u2039",
  0x8c: "\u0152",
  0x8e: "\u017d",
  0x91: "\u2018",
  0x92: "\u2019",
  0x93: "\u201c",
  0x94: "\u201d",
  0x95: "\u2022",
  0x96: "\u2013",
  0x97: "\u2014",
  0x98: "\u02dc",
  0x99: "\u2122",
  0x9a: "\u0161",
  0x9b: "\u203a",
  0x9c: "\u0153",
  0x9e: "\u017e",
  0x9f: "\u0178",
};

const BOILERPLATE_PREFIX_RE =
  /^(?:(?:share[^\S\ufeff]+this|share[^\S\ufeff]+on|follow[^\S\ufeff]+us(?:[^\S\ufeff]+on)?|read[^\S\ufeff]+more|also[^\S\ufeff]+read|related[^\S\ufeff]+articles?|related[^\S\ufeff]+stories|more[^\S\ufeff]+from|sign[^\S\ufeff]+up|subscribe(?:[^\S\ufeff]+now)?|advertisement|sponsored(?:[^\S\ufeff]+content)?|comments[^\S\ufeff]+are[^\S\ufeff]+closed|leave[^\S\ufeff]+a[^\S\ufeff]+comment|click[^\S\ufeff]+here|print[^\S\ufeff]+this|email[^\S\ufeff]+this|copy[^\S\ufeff]+link|all[^\S\ufeff]+rights[^\S\ufeff]+reserved)(?=$|[^\p{L}\p{N}_])|(?:copyright[^\S\ufeff]*©|topics?:|tags?:)(?=[\p{L}\p{N}_]))/iu;

const PARAGRAPH_SPLIT_RE = /\n(?:[^\S\ufeff]|\x85)*\n/;
const PY_NON_WS_RE = /[^\s\x85]|\ufeff/;

const BOILERPLATE_EXACT = new Set([
  "share",
  "tweet",
  "email",
  "print",
  "save",
  "follow",
  "comments",
  "advertisement",
  "subscribe",
  "read more",
  "topics",
  "tags",
]);

const CC_CF_RE = /[\p{Cc}\p{Cf}]/u;

function isHtml5InvalidCodePoint(cp: number): boolean {
  if (cp >= 0xfdd0 && cp <= 0xfdef) return true;
  if ((cp & 0xffff) >= 0xfffe) return true;
  if (cp >= 0x01 && cp <= 0x08) return true;
  if (cp === 0x0b || (cp >= 0x0e && cp <= 0x1f) || cp === 0x7f) return true;
  if (cp >= 0x80 && cp <= 0x9f && HTML5_C1_REPLACEMENTS[cp] === undefined) return true;
  return false;
}

function decodeNumericEntity(rawCodePoint: number): string {
  if (!Number.isFinite(rawCodePoint) || rawCodePoint <= 0 || rawCodePoint > 0x10ffff) {
    return "\ufffd";
  }
  if (rawCodePoint >= 0xd800 && rawCodePoint <= 0xdfff) {
    return "\ufffd";
  }
  const c1Mapped = HTML5_C1_REPLACEMENTS[rawCodePoint];
  if (c1Mapped !== undefined) {
    return c1Mapped;
  }
  if (isHtml5InvalidCodePoint(rawCodePoint)) {
    return "";
  }
  return String.fromCodePoint(rawCodePoint);
}

function unescapeHtmlEntities(text: string): string {
  return text.replace(
    HTML_ENTITY_RE,
    (
      full,
      dec: string | undefined,
      hex: string | undefined,
      named: string | undefined,
      legacy: string | undefined
    ) => {
      if (dec !== undefined) {
        return decodeNumericEntity(Number.parseInt(dec, 10));
      }
      if (hex !== undefined) {
        return decodeNumericEntity(Number.parseInt(hex, 16));
      }
      if (named !== undefined) {
        return NAMED_HTML_ENTITIES[named] ?? full;
      }
      if (legacy !== undefined && LEGACY_SEMICOLONLESS_ENTITIES.has(legacy)) {
        return NAMED_HTML_ENTITIES[legacy] ?? full;
      }
      return full;
    }
  );
}

/**
 * Normalizes a single paragraph to NFC, preserving Bangla ZWJ/ZWNJ ligatures
 * and stripping non-BMP astral characters so UTF-16 indices match backend BMP indices.
 */
export function normalizeEditorialParagraph(text: string | null | undefined): string {
  if (!text) return "";

  const unescaped = unescapeHtmlEntities(text);
  const nfc = unescaped.normalize("NFC");

  const cleaned: string[] = [];
  for (const ch of nfc) {
    const cp = ch.codePointAt(0)!;
    if (cp > 0xffff) continue;
    if (ch === "\u200d" || ch === "\u200c") {
      cleaned.push(ch);
      continue;
    }
    if (ch === "\u200b" || ch === "\ufeff" || ch === "\u00ad") {
      continue;
    }
    if (ch === "\n" || ch === "\r" || ch === "\t") {
      cleaned.push(" ");
      continue;
    }
    if (CC_CF_RE.test(ch)) {
      continue;
    }
    cleaned.push(ch);
  }

  return cleaned.join("").replace(/\s+/g, " ").trim();
}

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
 * plainText coordinates using a sweep-line where the shortest-span annotation
 * wins as primaryAnnotation.
 */
export function segmentFormattedParagraph(
  raw: string,
  annotations: EditorialAnnotation[]
): SegmentedParagraph {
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

/**
 * Matches backend _is_boilerplate_paragraph() rules 1:1.
 */
export function isBoilerplateParagraph(paragraph: string): boolean {
  const plain = parseMarkdownBlock(paragraph).plainText;
  const lowered = plain.toLowerCase().trim();
  if (!lowered) return true;
  if (BOILERPLATE_EXACT.has(lowered)) return true;
  if (plain.length < 180 && BOILERPLATE_PREFIX_RE.test(plain)) return true;

  let pipes = 0;
  for (const ch of plain) {
    if (ch === "|") pipes++;
  }
  if (pipes >= 2 && plain.length < 120) return true;
  return false;
}

/**
 * Splits body text into clean, substantive, BMP-safe paragraphs matching
 * backend extractor.split_into_paragraphs() 1:1 (including single-newline fallback
 * and boilerplate filtering).
 */
export function splitIntoEditorialParagraphs(text: string | null | undefined): string[] {
  if (!text || !PY_NON_WS_RE.test(text)) return [];

  const normalizedNewlines = text.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  let rawBlocks = normalizedNewlines
    .split(PARAGRAPH_SPLIT_RE)
    .filter((b) => PY_NON_WS_RE.test(b));
  if (rawBlocks.length <= 1) {
    rawBlocks = normalizedNewlines.split("\n").filter((b) => PY_NON_WS_RE.test(b));
  }

  const paragraphs: string[] = [];
  for (const block of rawBlocks) {
    const cleaned = normalizeEditorialParagraph(block);
    if (!cleaned || isBoilerplateParagraph(cleaned)) {
      continue;
    }
    paragraphs.push(cleaned);
  }
  return paragraphs;
}

function roundHalfToEven(value: number): number {
  if (!Number.isFinite(value)) return 0;
  const floor = Math.floor(value);
  const diff = value - floor;
  if (diff < 0.5) return floor;
  if (diff > 0.5) return floor + 1;
  return floor % 2 === 0 ? floor : floor + 1;
}

function truncateEditorialSnippet(text: string, maxChars = 260): string {
  if (!text) return "";
  const stripped = text.replace(HTML_TAG_RE, " ");
  const cleaned = normalizeEditorialParagraph(stripped);
  if (cleaned.length <= maxChars) return cleaned;

  let prefix = cleaned.slice(0, maxChars);
  const lastSpace = prefix.lastIndexOf(" ");
  if (lastSpace >= Math.floor(maxChars / 2)) {
    prefix = prefix.slice(0, lastSpace);
  }
  return normalizeEditorialParagraph(prefix.replace(/[ ,;:-]+$/, ""));
}

/**
 * Derives plainParagraphs, wordCount, readingTimeMin, and summary from stored
 * paragraphs matching backend router/extractor metric rules 1:1.
 */
export function deriveEditorialMetrics(paragraphs: readonly string[]): EditorialMetrics {
  const plainParagraphs = paragraphs.map((p) => parseMarkdownBlock(p).plainText);
  const wordCount = plainParagraphs.reduce((sum, p) => {
    const trimmed = p.trim();
    return sum + (trimmed ? trimmed.split(/\s+/).length : 0);
  }, 0);
  const readingTimeMin = Math.max(1, roundHalfToEven(wordCount / 220));
  const summary = truncateEditorialSnippet(plainParagraphs.slice(0, 2).join(" "), 260);
  return { plainParagraphs, wordCount, readingTimeMin, summary };
}

/**
 * Re-anchors existing annotations onto updated paragraphs using exact coordinates,
 * nearest-paragraph quote matching (case-sensitive then case-insensitive), and
 * clamped fallback matching backend _reanchor_annotations().
 */
export function reanchorAnnotationsLocally(
  annotations: EditorialAnnotation[],
  newParagraphs: readonly string[]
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

/**
 * Pure inline wrap edit transform (e.g., **bold**, *italic*) returning exact
 * replacement slice and updated selection bounds.
 */
export function applyWrapFormatEdit(
  body: string,
  selStart: number,
  selEnd: number,
  marker: string
): TextEditResult {
  const start = Math.max(0, Math.min(body.length, selStart));
  const end = Math.max(start, Math.min(body.length, selEnd));
  const selected = body.slice(start, end) || "text";
  const replacement = `${marker}${selected}${marker}`;
  const nextSelStart = start + marker.length;
  const nextSelEnd = nextSelStart + selected.length;
  const value = body.slice(0, start) + replacement + body.slice(end);
  return {
    value,
    replaceStart: start,
    replaceEnd: end,
    replacement,
    nextSelStart,
    nextSelEnd,
  };
}

/**
 * Pure line-prefix toggle transform (e.g., "# ", "## ", "### ", "> ", "- ")
 * returning exact line replacement slice and updated caret position.
 */
export function applyLinePrefixEdit(
  body: string,
  caretPos: number,
  prefix: string
): TextEditResult {
  const pos = Math.max(0, Math.min(body.length, caretPos));
  const lineStart = pos === 0 ? 0 : body.lastIndexOf("\n", pos - 1) + 1;
  const rawLineEnd = body.indexOf("\n", pos);
  const lineEnd = rawLineEnd === -1 ? body.length : rawLineEnd;
  const line = body.slice(lineStart, lineEnd);
  const stripped = line.replace(MD_BLOCK_PREFIX_RE, "");
  const replacement = line.startsWith(prefix) ? stripped : `${prefix}${stripped}`;
  const cursorPos = Math.min(
    lineStart + replacement.length,
    Math.max(lineStart, pos + (replacement.length - line.length))
  );
  const value = body.slice(0, lineStart) + replacement + body.slice(lineEnd);
  return {
    value,
    replaceStart: lineStart,
    replaceEnd: lineEnd,
    replacement,
    nextSelStart: cursorPos,
    nextSelEnd: cursorPos,
  };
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
  /\p{Nd}+(?:\.\p{Nd}+)+|[\p{L}\p{N}\p{M}\u200c\u200d]+(?:[-'’][\p{L}\p{N}\p{M}\u200c\u200d]+)*/gu;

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

const SENTENCE_FALLBACK_RE = /[^.!?।]+(?:[.!?।]+\s*|$)/g;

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

/**
 * Finds trimmed full-paragraph bounds for the given plain paragraph text.
 */
export function findParagraphBounds(text: string): TextBounds | null {
  return trimSegmentBounds(text, 0, text.length);
}

export interface ResolvedArticleSelection {
  paragraphIndex: number;
  startOffset: number;
  endOffset: number;
  quoteText: string;
  anchorRect: AnchorRect | null;
  clampedMultiParagraph: boolean;
}

interface BlockEndpoint {
  el: HTMLElement;
  idx: number;
  charOffset: number;
}

function toPlainAnchorRect(
  rect: DOMRect | undefined | null,
  fallbackEl?: HTMLElement | null
): AnchorRect | null {
  const r = rect && (rect.width > 0 || rect.height > 0) ? rect : fallbackEl?.getBoundingClientRect?.();
  if (!r) return null;
  return {
    left: r.left,
    top: r.top,
    bottom: r.bottom,
    right: r.right,
    width: r.width,
    height: r.height,
  };
}

/**
 * Resolves a DOM Selection inside `.article-body` to a single-paragraph highlight
 * range, including full-paragraph selections whose end endpoint lands at offset 0
 * of the following block or at a container boundary on `.article-body`.
 * True multi-paragraph selections are clamped to the first non-empty selected
 * paragraph with `clampedMultiParagraph: true`.
 */
export function resolveSelectionInArticle(
  articleBodyEl: HTMLElement,
  selection: Selection | null,
  plainParagraphs: readonly string[]
): ResolvedArticleSelection | null {
  if (!selection || selection.rangeCount === 0 || selection.isCollapsed) {
    return null;
  }

  const range = selection.getRangeAt(0);
  if (!articleBodyEl.contains(range.commonAncestorContainer)) {
    return null;
  }

  const blocks = Array.from(articleBodyEl.querySelectorAll<HTMLElement>("[data-paragraph-index]"));
  if (blocks.length === 0) {
    return null;
  }

  const blockByIndex = new Map<number, HTMLElement>();
  for (const el of blocks) {
    const rawIdx = el.getAttribute("data-paragraph-index");
    const idx = rawIdx !== null ? Number(rawIdx) : NaN;
    if (Number.isInteger(idx) && idx >= 0 && idx < plainParagraphs.length) {
      blockByIndex.set(idx, el);
    }
  }

  const getValidBlockIndex = (el: HTMLElement): number | null => {
    const rawIdx = el.getAttribute("data-paragraph-index");
    const idx = rawIdx !== null ? Number(rawIdx) : NaN;
    if (!Number.isInteger(idx) || idx < 0 || idx >= plainParagraphs.length) {
      return null;
    }
    return idx;
  };

  const resolveEndpoint = (node: Node, offset: number, isEnd: boolean): BlockEndpoint | null => {
    const baseEl = node.nodeType === Node.ELEMENT_NODE ? (node as HTMLElement) : node.parentElement;
    const blockEl = baseEl?.closest?.("[data-paragraph-index]") as HTMLElement | null;
    if (blockEl && articleBodyEl.contains(blockEl)) {
      const idx = getValidBlockIndex(blockEl);
      if (idx === null) return null;
      const charOffset = resolveParagraphOffset(blockEl, node, offset);
      if (charOffset === null) return null;
      return { el: blockEl, idx, charOffset };
    }

    if (node.nodeType === Node.ELEMENT_NODE && articleBodyEl.contains(node)) {
      const childCount = node.childNodes.length;
      const clamped = Math.max(0, Math.min(offset, childCount));
      const boundaryChild = clamped < childCount ? node.childNodes[clamped] : null;

      if (!isEnd) {
        for (const el of blocks) {
          if (isTextBeforeBoundary(el, node, boundaryChild)) continue;
          const idx = getValidBlockIndex(el);
          if (idx !== null) {
            return { el, idx, charOffset: 0 };
          }
        }
        return null;
      }

      let lastCandidate: HTMLElement | null = null;
      for (const el of blocks) {
        if (!isTextBeforeBoundary(el, node, boundaryChild)) break;
        lastCandidate = el;
      }
      if (!lastCandidate) return null;
      const idx = getValidBlockIndex(lastCandidate);
      if (idx === null) return null;
      return { el: lastCandidate, idx, charOffset: (plainParagraphs[idx] ?? "").length };
    }

    return null;
  };

  const rawA = resolveEndpoint(range.startContainer, range.startOffset, false);
  const rawB = resolveEndpoint(range.endContainer, range.endOffset, true);
  if (!rawA || !rawB) {
    return null;
  }

  let start = rawA;
  let end = rawB;
  if (end.idx < start.idx || (end.idx === start.idx && end.charOffset < start.charOffset)) {
    start = rawB;
    end = rawA;
  }

  let targetIdx = start.idx;
  let rawStart = start.charOffset;
  let rawEnd = end.charOffset;
  let clampedMultiParagraph = false;

  if (start.idx !== end.idx) {
    const startText = plainParagraphs[start.idx] ?? "";
    if (end.idx === start.idx + 1 && end.charOffset === 0) {
      targetIdx = start.idx;
      rawStart = start.charOffset;
      rawEnd = startText.length;
    } else if (
      end.idx === start.idx + 1 &&
      start.charOffset >= startText.length &&
      end.charOffset > 0
    ) {
      targetIdx = end.idx;
      rawStart = 0;
      rawEnd = end.charOffset;
    } else {
      let chosen: { idx: number; s: number; e: number } | null = null;
      for (let p = start.idx; p <= end.idx; p += 1) {
        const pText = plainParagraphs[p] ?? "";
        const s = Math.max(0, Math.min(p === start.idx ? start.charOffset : 0, pText.length));
        const e = Math.max(s, Math.min(p === end.idx ? end.charOffset : pText.length, pText.length));
        if (!trimSegmentBounds(pText, s, e)) continue;
        if (!chosen) {
          chosen = { idx: p, s, e };
        } else {
          clampedMultiParagraph = true;
          break;
        }
      }
      if (!chosen) return null;
      targetIdx = chosen.idx;
      rawStart = chosen.s;
      rawEnd = chosen.e;
    }
  }

  const paraText = plainParagraphs[targetIdx] ?? "";
  const clampedStart = Math.max(0, Math.min(rawStart, paraText.length));
  const clampedEnd = Math.max(clampedStart, Math.min(rawEnd, paraText.length));
  const trimmed = trimSegmentBounds(paraText, clampedStart, clampedEnd);
  if (!trimmed) {
    return null;
  }

  const targetBlockEl = blockByIndex.get(targetIdx) ?? null;
  return {
    paragraphIndex: targetIdx,
    startOffset: trimmed.start,
    endOffset: trimmed.end,
    quoteText: trimmed.text,
    anchorRect: toPlainAnchorRect(range.getBoundingClientRect?.(), targetBlockEl),
    clampedMultiParagraph,
  };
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
