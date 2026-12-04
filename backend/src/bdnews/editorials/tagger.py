"""Deterministic whole-word BCS Essay theme auto-tagger."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from bdnews.editorials.config import EditorialThemeConfig


@dataclass(frozen=True)
class _CompiledTheme:
    theme_id: str
    order: int
    patterns: tuple[re.Pattern[str], ...]


def _compile_keyword(keyword: str) -> re.Pattern[str]:
    escaped = re.escape(keyword.strip())
    # Allow flexible whitespace inside multi-word phrases.
    escaped = escaped.replace(r"\ ", r"\s+")
    return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.IGNORECASE)


def compile_theme_matchers(themes: Sequence[EditorialThemeConfig]) -> list[_CompiledTheme]:
    """Pre-compile whole-word case-insensitive keyword regexes for BCS themes."""
    compiled: list[_CompiledTheme] = []
    for idx, theme in enumerate(themes):
        patterns = tuple(_compile_keyword(kw) for kw in theme.keywords if kw.strip())
        compiled.append(_CompiledTheme(theme_id=theme.id, order=idx, patterns=patterns))
    return compiled


def tag_editorial(
    title: str,
    body_text: str,
    themes: Sequence[EditorialThemeConfig],
    *,
    max_themes: int = 2,
) -> list[str]:
    """Score editorial text against BCS themes and return up to max_themes matching IDs.

    Title hits weigh 3 points each; body hits weigh 1 point each (capped at 3 per keyword).
    Themes with score >= 3 are preferred; if none reaches 3, falls back to score >= 2.
    """
    if not themes or max_themes <= 0:
        return []

    scored: list[tuple[int, int, str]] = []
    for compiled in compile_theme_matchers(themes):
        score = 0
        for pattern in compiled.patterns:
            if title:
                title_hits = len(pattern.findall(title))
                score += title_hits * 3
            if body_text:
                body_hits = min(3, len(pattern.findall(body_text)))
                score += body_hits
        if score >= 2:
            scored.append((-score, compiled.order, compiled.theme_id))

    if not scored:
        return []

    scored.sort()
    strong = [tid for neg_score, _, tid in scored if -neg_score >= 3]
    if strong:
        return strong[:max_themes]
    return [tid for _, _, tid in scored[:max_themes]]
