"""Factory and error-classification helpers for google-genai clients."""

from __future__ import annotations

import re
from datetime import timedelta

from google import genai
from google.genai import types

from bdnews.config import AppConfig

_RETRY_DELAY_RE = re.compile(r"retryDelay['\"]?\s*:\s*['\"]?(\d+)(?:\.\d+)?s", re.IGNORECASE)
_RETRY_IN_RE = re.compile(r"retry in\s+(?:(\d+)h)?(?:(\d+)m)?(\d+)(?:\.\d+)?s", re.IGNORECASE)


def create_genai_client(config: AppConfig) -> genai.Client:
    """Create a Gemini client using configured timeout (ms) and disabling hidden SDK retries."""
    return genai.Client(
        api_key=config.llm.api_key,
        http_options=types.HttpOptions(
            timeout=config.llm.timeout_seconds * 1000,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


def _extract_retry_seconds(message: str) -> int | None:
    match = _RETRY_DELAY_RE.search(message)
    if match:
        return int(match.group(1))
    in_match = _RETRY_IN_RE.search(message)
    if in_match:
        hours = int(in_match.group(1) or 0)
        mins = int(in_match.group(2) or 0)
        secs = int(in_match.group(3) or 0)
        return hours * 3600 + mins * 60 + secs
    return None


def classify_error_cooldown(exc: Exception) -> tuple[timedelta, str]:
    """Classify a Gemini/Gemma API failure into (cooldown_duration, reason_code)."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    msg = str(exc)
    lower = msg.lower()

    if code == 404 or "not_found" in lower or "is no longer available" in lower:
        return (timedelta(days=7), "not_found")

    if code == 429 or any(
        marker in lower for marker in ("429", "resource_exhausted", "quota", "rate limit")
    ):
        retry_secs = _extract_retry_seconds(msg)
        if "limit: 0" in lower or "perday" in lower or "per day" in lower:
            secs = max(3600, min(86400, retry_secs)) if retry_secs else 12 * 3600
            return (timedelta(seconds=secs), "quota_daily_or_zero")
        secs = max(60, min(600, retry_secs)) if retry_secs else 90
        return (timedelta(seconds=secs), "rate_limit_minute")

    if code in {503, 504} or any(
        marker in lower
        for marker in ("503", "unavailable", "504", "deadline_exceeded", "timed out", "timeout")
    ):
        return (timedelta(minutes=5), "transient_unavailable")

    return (timedelta(minutes=3), "api_error")
