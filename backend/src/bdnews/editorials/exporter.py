"""Markdown notebook exporter for BCS Essay annotations."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence

from bdnews.editorials.config import EditorialThemeConfig
from bdnews.editorials.models import NotebookAnnotationItem, NoteType

_NOTE_TYPE_ORDER: tuple[tuple[NoteType, str], ...] = (
    ("data_stat", "Data & Statistics"),
    ("policy_concept", "Policy & Concepts"),
    ("argument_quote", "Arguments & Quotes"),
    ("vocabulary", "Vocabulary & Phrases"),
    ("note", "General Notes"),
)


def _format_annotation_block(item: NotebookAnnotationItem) -> list[str]:
    lines: list[str] = []
    quote = item.quote_text.replace("\n", " ").strip()
    lines.append(f'> "{quote}"')
    lines.append("")

    body = item.note_body.strip()
    if body:
        lines.append(body)
        lines.append("")

    date_str = item.published_at.strftime("%Y-%m-%d")
    if item.article_url:
        citation = (
            f'— {item.source_name}, ["{item.article_title}"]({item.article_url}) ({date_str})'
        )
    else:
        citation = f'— {item.source_name}, "{item.article_title}" ({date_str})'
    lines.append(citation)
    lines.append("")
    return lines


def render_notebook_markdown(
    annotations: Sequence[NotebookAnnotationItem],
    themes_by_id: Mapping[str, EditorialThemeConfig],
) -> str:
    """Render annotations grouped by BCS Theme (Untagged last) and Note Type."""
    lines: list[str] = ["# BCS Essay Notebook", ""]
    if not annotations:
        lines.append("_No annotations matched the current filters._")
        lines.append("")
        return "\n".join(lines)

    by_theme: dict[str | None, list[NotebookAnnotationItem]] = defaultdict(list)
    for item in annotations:
        key = item.theme_id if item.theme_id else None
        by_theme[key].append(item)

    ordered_keys: list[str | None] = [tid for tid in themes_by_id if tid in by_theme]
    extra_keys = sorted(
        tid for tid in by_theme if tid is not None and tid not in themes_by_id
    )
    ordered_keys.extend(extra_keys)
    if None in by_theme:
        ordered_keys.append(None)

    for theme_key in ordered_keys:
        if theme_key is None:
            theme_heading = "Untagged / General"
        elif theme_key in themes_by_id:
            theme_heading = themes_by_id[theme_key].label
        else:
            theme_heading = theme_key

        lines.append(f"## {theme_heading}")
        lines.append("")

        items_in_theme = by_theme[theme_key]
        by_type: dict[NoteType, list[NotebookAnnotationItem]] = defaultdict(list)
        for item in items_in_theme:
            by_type[item.note_type].append(item)

        for note_type, type_heading in _NOTE_TYPE_ORDER:
            typed_items = by_type.get(note_type)
            if not typed_items:
                continue
            lines.append(f"### {type_heading}")
            lines.append("")
            for item in typed_items:
                lines.extend(_format_annotation_block(item))

    return "\n".join(lines).rstrip() + "\n"
