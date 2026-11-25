"""Unicode, URL, snippet, and Bangla/English timestamp normalization."""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

DHAKA_TZ = ZoneInfo("Asia/Dhaka")

_ZWJ = "\u200d"
_ZWNJ = "\u200c"
_STRIP_EXPLICIT = {"\u200b", "\ufeff", "\u00ad"}

_BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

_BANGLA_MONTHS: dict[str, str] = {
    "জানুয়ারি": "Jan",
    "জানুয়ারী": "Jan",
    "জানু": "Jan",
    "ফেব্রুয়ারি": "Feb",
    "ফেব্রুয়ারী": "Feb",
    "ফেব": "Feb",
    "মার্চ": "Mar",
    "এপ্রিল": "Apr",
    "মে": "May",
    "জুন": "Jun",
    "জুলাই": "Jul",
    "আগস্ট": "Aug",
    "আগষ্ট": "Aug",
    "সেপ্টেম্বর": "Sep",
    "সেপ্টেম্বার": "Sep",
    "সেপ্ট": "Sep",
    "অক্টোবর": "Oct",
    "অক্টোবার": "Oct",
    "নভেম্বর": "Nov",
    "নভেম্বার": "Nov",
    "ডিসেম্বর": "Dec",
    "ডিসেম্বার": "Dec",
}

_TRACKING_EXACT = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "amp"}
_HTML_TAG_RE = re.compile(r"<[a-zA-Z!/][^>]*>")
_WHITESPACE_RE = re.compile(r"\s+")

_BN_RELATIVE_RE = re.compile(r"^(\d+)\s*(সেকেন্ড|মিনিট|ঘণ্টা|ঘন্টা|দিন)\s*আগে$")
_EN_RELATIVE_RE = re.compile(
    r"^(\d+)\s*(second|seconds|sec|minute|minutes|min|hour|hours|hr|hrs|day|days)\s*ago$",
    re.IGNORECASE,
)

_STRPTIME_FORMATS = (
    "%d %b %Y, %H:%M:%S",
    "%d %b %Y, %H:%M",
    "%d %b %Y %H:%M:%S",
    "%d %b %Y %H:%M",
    "%d %B %Y, %H:%M:%S",
    "%d %B %Y, %H:%M",
    "%d %B %Y %H:%M:%S",
    "%d %B %Y %H:%M",
    "%b %d, %Y %H:%M:%S",
    "%b %d, %Y %H:%M",
    "%B %d, %Y %H:%M:%S",
    "%B %d, %Y %H:%M",
    "%d %b %Y",
    "%d %B %Y",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%d/%m/%Y %H:%M",
)


def normalize_text(text: str | None) -> str:
    """Normalize text to Unicode NFC while preserving Bangla ZWJ/ZWNJ ligatures."""
    if not text:
        return ""

    unescaped = html.unescape(text)
    nfc = unicodedata.normalize("NFC", unescaped)

    cleaned_chars: list[str] = []
    for ch in nfc:
        if ch in (_ZWJ, _ZWNJ):
            cleaned_chars.append(ch)
            continue
        if ch in _STRIP_EXPLICIT:
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cf"):
            if ch in ("\n", "\r", "\t"):
                cleaned_chars.append(" ")
            continue
        cleaned_chars.append(ch)

    return _WHITESPACE_RE.sub(" ", "".join(cleaned_chars)).strip()


def canonicalize_url(url: str, base_url: str | None = None) -> str:
    """Resolve, validate http/https scheme, strip tracking params, and normalize URL."""
    raw = (url or "").strip()
    if not raw:
        raise ValueError("URL cannot be empty")

    if base_url:
        raw = urljoin(base_url, raw)

    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported URL scheme: {scheme!r}")
    if not parts.netloc:
        raise ValueError(f"URL missing host: {raw!r}")

    host = parts.hostname.lower() if parts.hostname else ""
    if not host:
        raise ValueError(f"URL missing hostname: {raw!r}")

    port = parts.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    netloc = f"{host}:{port}" if port else host

    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
        if not path:
            path = "/"

    filtered_params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_EXACT
    ]
    filtered_params.sort(key=lambda item: (item[0], item[1]))
    query = urlencode(filtered_params, doseq=True)

    return urlunsplit((scheme, netloc, path, query, ""))


def article_id_for_url(canonical_url: str) -> str:
    """Return a stable 24-hex-char SHA-256 prefix ID for a canonicalized URL."""
    return hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:24]


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=DHAKA_TZ).astimezone(UTC)
    return dt.astimezone(UTC)


def _translate_bangla_datetime_tokens(text: str) -> str:
    translated = text.translate(_BANGLA_DIGITS)
    for bn_month, en_month in _BANGLA_MONTHS.items():
        if bn_month in translated:
            translated = translated.replace(bn_month, en_month)
    return translated


def parse_published_at(raw: str | None, fallback_utc: datetime) -> datetime:
    """Parse Bangla, English, ISO, RFC2822, or relative dates into UTC datetime."""
    fb_utc = (
        fallback_utc.astimezone(UTC)
        if fallback_utc.tzinfo is not None
        else fallback_utc.replace(tzinfo=UTC)
    )
    cleaned = normalize_text(raw)
    if not cleaned:
        return fb_utc

    translated = _translate_bangla_datetime_tokens(cleaned)
    lowered = translated.lower()

    if lowered in {"এইমাত্র", "just now", "আজ", "today"}:
        return fb_utc
    if lowered in {"গতকাল", "yesterday"}:
        return fb_utc - timedelta(days=1)

    bn_rel = _BN_RELATIVE_RE.match(translated)
    if bn_rel:
        amount = int(bn_rel.group(1))
        unit = bn_rel.group(2)
        if unit == "সেকেন্ড":
            return fb_utc - timedelta(seconds=amount)
        if unit == "মিনিট":
            return fb_utc - timedelta(minutes=amount)
        if unit in {"ঘণ্টা", "ঘন্টা"}:
            return fb_utc - timedelta(hours=amount)
        if unit == "দিন":
            return fb_utc - timedelta(days=amount)

    en_rel = _EN_RELATIVE_RE.match(translated)
    if en_rel:
        amount = int(en_rel.group(1))
        unit = en_rel.group(2).lower()
        if unit.startswith("sec"):
            return fb_utc - timedelta(seconds=amount)
        if unit.startswith("min"):
            return fb_utc - timedelta(minutes=amount)
        if unit.startswith(("hour", "hr")):
            return fb_utc - timedelta(hours=amount)
        if unit.startswith("day"):
            return fb_utc - timedelta(days=amount)

    # Try ISO-8601 directly (handles 'Z' and explicit offsets).
    try:
        iso_candidate = translated.replace(" BD", " +06:00").replace(" BDT", "+06:00")
        parsed_iso = datetime.fromisoformat(iso_candidate)
        return _ensure_utc(parsed_iso)
    except ValueError:
        pass

    # Try RFC 2822 (common RSS pubDate format).
    try:
        parsed_rfc = parsedate_to_datetime(translated)
        if parsed_rfc is not None:
            return _ensure_utc(parsed_rfc)
    except (TypeError, ValueError):
        pass

    # Clean common suffixes like "BDT" / "BST" / "PM" spacing and try strptime patterns.
    stripped = re.sub(r"\s*(BDT|BST|\+06:00|\+0600)$", "", translated, flags=re.IGNORECASE).strip()
    for fmt in _STRPTIME_FORMATS:
        try:
            parsed = datetime.strptime(stripped, fmt)
            return _ensure_utc(parsed)
        except ValueError:
            continue

    return fb_utc


def truncate_snippet(text: str | None, max_chars: int = 400) -> str:
    """Strip inline HTML tags, normalize text, and truncate cleanly on a word boundary."""
    if not text:
        return ""
    stripped = _HTML_TAG_RE.sub(" ", text)
    cleaned = normalize_text(stripped)
    if len(cleaned) <= max_chars:
        return cleaned

    prefix = cleaned[:max_chars]
    last_space = prefix.rfind(" ")
    if last_space >= max_chars // 2:
        prefix = prefix[:last_space]
    return prefix.rstrip(" ,;:-")
