"""Paragraph-level HTML/text extraction and Unicode normalization for editorials."""

from __future__ import annotations

import html as html_lib
import re
import unicodedata
from collections.abc import Sequence
from datetime import UTC, datetime

import trafilatura
from bs4 import BeautifulSoup, Tag

from bdnews.config import Language
from bdnews.editorials.models import ExtractedEditorial
from bdnews.ingest.normalize import parse_published_at, truncate_snippet

_ZWJ = "\u200d"
_ZWNJ = "\u200c"
_STRIP_EXPLICIT = {"\u200b", "\ufeff", "\u00ad"}
_WHITESPACE_RE = re.compile(r"\s+")
_PARAGRAPH_SPLIT_RE = re.compile(r"\n\s*\n")

_MD_BLOCK_PREFIX_RE = re.compile(r"^(?:###\s+|##\s+|#\s+|>\s+|[-*+]\s+)")
_MD_INLINE_RE = re.compile(
    r"\*\*\*([^\n*]+?)\*\*\*"
    r"|\*\*([^\n*]+?)\*\*"
    r"|__([^\n_]+?)__"
    r"|\*([^\s*\n](?:[^\n*]*?[^\s*\n])?)\*"
    r"|`([^\n`]+?)`"
)

_BOILERPLATE_PREFIX_RE = re.compile(
    r"^(?:"
    r"share\s+this|share\s+on|follow\s+us(?:\s+on)?|read\s+more|also\s+read|"
    r"related\s+articles?|related\s+stories|more\s+from|sign\s+up|subscribe(?:\s+now)?|"
    r"advertisement|sponsored(?:\s+content)?|comments\s+are\s+closed|leave\s+a\s+comment|"
    r"click\s+here|print\s+this|email\s+this|copy\s+link|all\s+rights\s+reserved|"
    r"copyright\s*©|topics?:|tags?:"
    r")\b",
    re.IGNORECASE,
)

_BOILERPLATE_EXACT = {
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
}


def normalize_paragraph(text: str | None) -> str:
    """Normalize a single paragraph to NFC, preserving ZWJ/ZWNJ and stripping non-BMP astral chars.

    Stripping characters with ``ord(ch) > 0xFFFF`` keeps Python string indices 1:1 identical
    with JavaScript UTF-16 code unit indices used for browser Selection offsets.
    """
    if not text:
        return ""

    unescaped = html_lib.unescape(text)
    nfc = unicodedata.normalize("NFC", unescaped)

    cleaned: list[str] = []
    for ch in nfc:
        if ord(ch) > 0xFFFF:
            continue
        if ch in (_ZWJ, _ZWNJ):
            cleaned.append(ch)
            continue
        if ch in _STRIP_EXPLICIT:
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cf"):
            if ch in ("\n", "\r", "\t"):
                cleaned.append(" ")
            continue
        cleaned.append(ch)

    return _WHITESPACE_RE.sub(" ", "".join(cleaned)).strip()


def strip_markdown_block(raw: str | None) -> str:
    """Strip block prefixes (#, >, -) and inline Markdown (**bold**, *italic*, `code`).

    Leaves single underscores (such as snake_case identifiers) untouched and matches
    the frontend Markdown scanner so visible DOM text offsets align 1:1.
    """
    if not raw:
        return ""
    without_prefix = _MD_BLOCK_PREFIX_RE.sub("", raw, count=1)

    def _replace_inline(match: re.Match[str]) -> str:
        for group in match.groups():
            if group is not None:
                return group
        return match.group(0)

    return _MD_INLINE_RE.sub(_replace_inline, without_prefix)


def strip_markdown_paragraphs(paragraphs: Sequence[str]) -> str:
    """Return plain-text body joined by blank lines from Markdown-enabled paragraphs."""
    return "\n\n".join(strip_markdown_block(p) for p in paragraphs if p)


def _is_boilerplate_paragraph(paragraph: str) -> bool:
    plain = strip_markdown_block(paragraph)
    lowered = plain.lower().strip()
    if not lowered:
        return True
    if lowered in _BOILERPLATE_EXACT:
        return True
    if len(plain) < 180 and _BOILERPLATE_PREFIX_RE.match(plain):
        return True
    if plain.count("|") >= 2 and len(plain) < 120:
        return True
    return False


def split_into_paragraphs(text: str | None) -> list[str]:
    """Split body text into clean, substantive, BMP-safe paragraphs."""
    if not text or not text.strip():
        return []

    normalized_newlines = text.replace("\r\n", "\n").replace("\r", "\n")
    raw_blocks = [b for b in _PARAGRAPH_SPLIT_RE.split(normalized_newlines) if b.strip()]
    if len(raw_blocks) <= 1:
        raw_blocks = [b for b in normalized_newlines.split("\n") if b.strip()]

    paragraphs: list[str] = []
    for block in raw_blocks:
        cleaned = normalize_paragraph(block)
        if not cleaned or _is_boilerplate_paragraph(cleaned):
            continue
        paragraphs.append(cleaned)
    return paragraphs


def detect_editorial_language(text: str) -> Language:
    """Return 'bn' if Bengali Unicode block chars are >= 20% of letter chars, else 'en'."""
    if not text:
        return "en"
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return "en"
    bn_count = sum(1 for ch in letters if "\u0980" <= ch <= "\u09ff")
    return "bn" if (bn_count / len(letters)) >= 0.20 else "en"


def _doc_get(doc: object, key: str) -> object:
    if doc is None:
        return None
    if isinstance(doc, dict):
        return doc.get(key)
    as_dict = getattr(doc, "as_dict", None)
    if callable(as_dict):
        mapping = as_dict()
        if isinstance(mapping, dict):
            return mapping.get(key)
    return getattr(doc, key, None)


def _first_meta(soup: BeautifulSoup, attrs_list: list[dict[str, str]]) -> str | None:
    for attrs in attrs_list:
        tag = soup.find("meta", attrs=attrs)  # type: ignore[arg-type]
        if tag and tag.get("content"):
            val = normalize_paragraph(str(tag["content"]))
            if val:
                return val
    return None


def _word_count(paragraphs: Sequence[str]) -> int:
    return sum(len(strip_markdown_block(p).split()) for p in paragraphs)


def _serialize_inline_markdown(node: object) -> str:
    if not isinstance(node, Tag):
        return str(node)
    tag_name = node.name.lower()
    inner = "".join(_serialize_inline_markdown(child) for child in node.children)
    if not inner.strip():
        return inner
    if tag_name in {"strong", "b"}:
        return f"**{inner.strip()}**"
    if tag_name in {"em", "i"}:
        return f"*{inner.strip()}*"
    if tag_name == "code":
        return f"`{inner.strip()}`"
    return inner


def _extract_bs_markdown_blocks(soup: BeautifulSoup) -> list[str]:
    container = soup.find("article") or soup.find("main") or soup.body or soup
    blocks: list[str] = []
    seen_texts: set[str] = set()
    for tag in container.find_all(["h1", "h2", "h3", "h4", "blockquote", "p", "li"]):
        # Skip nested p/li inside blockquote already processed
        if tag.name != "blockquote" and tag.find_parent("blockquote") is not None:
            continue
        raw = normalize_paragraph(_serialize_inline_markdown(tag))
        if not raw:
            continue
        if tag.name == "h1":
            line = f"# {raw}"
        elif tag.name == "h2":
            line = f"## {raw}"
        elif tag.name in {"h3", "h4"}:
            line = f"### {raw}"
        elif tag.name == "blockquote":
            line = f"> {raw}"
        elif tag.name == "li":
            line = f"- {raw}"
        else:
            line = raw
        if line in seen_texts or _is_boilerplate_paragraph(line):
            continue
        seen_texts.add(line)
        blocks.append(line)
    return blocks


def extract_editorial_document(
    html: str,
    *,
    fallback_title: str = "",
    fallback_author: str | None = None,
    url: str | None = None,
    now_utc: datetime | None = None,
) -> ExtractedEditorial:
    """Extract normalized editorial paragraphs (preserving Markdown headings/emphasis) from HTML."""
    ref_utc = now_utc or datetime.now(UTC)
    if not html or not html.strip():
        clean_title = normalize_paragraph(fallback_title)
        clean_author = normalize_paragraph(fallback_author) or None
        return ExtractedEditorial(
            title=clean_title,
            author=clean_author,
            published_at=ref_utc,
            paragraphs=[],
            word_count=0,
            reading_time_min=1,
            summary="",
            language=detect_editorial_language(clean_title),
            sitename=None,
        )

    doc = trafilatura.bare_extraction(
        html,
        url=url,
        include_comments=False,
        include_tables=False,
        include_formatting=True,
        favor_recall=True,
    )

    raw_text = str(_doc_get(doc, "text") or _doc_get(doc, "raw_text") or "")
    paragraphs = split_into_paragraphs(raw_text)

    soup = BeautifulSoup(html, "lxml")

    if not paragraphs or _word_count(paragraphs) < 30:
        bs_paragraphs = _extract_bs_markdown_blocks(soup)
        if _word_count(bs_paragraphs) > _word_count(paragraphs):
            paragraphs = bs_paragraphs

    raw_title = _doc_get(doc, "title")
    if not raw_title:
        raw_title = _first_meta(
            soup,
            [
                {"property": "og:title"},
                {"name": "twitter:title"},
                {"name": "title"},
            ],
        )
    if not raw_title:
        h1 = soup.find("h1")
        if h1:
            raw_title = h1.get_text(" ", strip=True)
    if not raw_title and soup.title:
        raw_title = soup.title.get_text(" ", strip=True)
    title = normalize_paragraph(str(raw_title or fallback_title))

    raw_author = _doc_get(doc, "author")
    if not raw_author:
        raw_author = _first_meta(
            soup,
            [
                {"name": "author"},
                {"property": "article:author"},
                {"name": "byl"},
            ],
        )
    author = normalize_paragraph(str(raw_author or fallback_author or "")) or None

    raw_date = _doc_get(doc, "date")
    if not raw_date:
        raw_date = _first_meta(
            soup,
            [
                {"property": "article:published_time"},
                {"name": "pubdate"},
                {"name": "publishdate"},
                {"name": "date"},
            ],
        )
    if not raw_date:
        time_tag = soup.find("time")
        if time_tag:
            raw_date = time_tag.get("datetime") or time_tag.get_text(" ", strip=True)
    published_at = parse_published_at(str(raw_date) if raw_date else None, ref_utc)

    plain_paragraphs = [strip_markdown_block(p) for p in paragraphs]
    raw_desc = normalize_paragraph(str(_doc_get(doc, "description") or ""))
    if len(raw_desc) >= 30:
        summary_source = raw_desc
    else:
        summary_source = " ".join(plain_paragraphs[:2])
    summary = normalize_paragraph(truncate_snippet(summary_source, max_chars=260))

    raw_sitename = _doc_get(doc, "sitename") or _first_meta(
        soup, [{"property": "og:site_name"}]
    )
    sitename = normalize_paragraph(str(raw_sitename or "")) or None

    words = _word_count(paragraphs)
    reading_time_min = max(1, round(words / 220))
    language = detect_editorial_language(f"{title} {' '.join(plain_paragraphs)}")

    return ExtractedEditorial(
        title=title,
        author=author,
        published_at=published_at,
        paragraphs=paragraphs,
        word_count=words,
        reading_time_min=reading_time_min,
        summary=summary,
        language=language,
        sitename=sitename,
    )
