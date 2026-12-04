"""Tests for EditorialStore persistence, annotations bounds, cascade, and Markdown export."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from bdnews.editorials.config import load_editorials_config
from bdnews.editorials.exporter import render_notebook_markdown
from bdnews.editorials.models import CreateAnnotationRequest, PatchAnnotationRequest
from bdnews.editorials.storage import EditorialStore

REPO_ROOT = Path(__file__).resolve().parents[2]
EDITORIALS_YAML = REPO_ROOT / "config" / "editorials.yaml"


def test_scraped_article_non_overwrite_and_filters(tmp_path: Path) -> None:
    now = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
    with EditorialStore(tmp_path / "editorials.db") as store:
        aid, inserted = store.insert_scraped_article(
            article_id="art1",
            source_id="daily_star_editorial",
            source_name="The Daily Star Editorial",
            scope="bangladesh",
            language="en",
            url="https://www.thedailystar.net/opinion/editorial/news/test-1",
            title="LDC Graduation Challenges",
            author="Editorial Board",
            published_at=now,
            fetched_at=now,
            word_count=240,
            reading_time_min=2,
            summary="Bangladesh prepares for LDC graduation in 2026.",
            paragraphs=["Paragraph zero on LDC graduation.", "Paragraph one on export diversity."],
            themes=["economy_ldc"],
        )
        assert aid == "art1"
        assert inserted is True

        # Re-inserting same URL must NOT overwrite paragraphs_json.
        aid2, inserted2 = store.insert_scraped_article(
            article_id="art1_dup",
            source_id="daily_star_editorial",
            source_name="The Daily Star Editorial",
            scope="bangladesh",
            language="en",
            url="https://www.thedailystar.net/opinion/editorial/news/test-1",
            title="Changed Title",
            author=None,
            published_at=now,
            fetched_at=now,
            word_count=10,
            reading_time_min=1,
            summary="Changed",
            paragraphs=["Overwritten paragraph"],
            themes=["geopolitics_ir"],
        )
        assert aid2 == "art1"
        assert inserted2 is False

        detail = store.get_article("art1")
        assert detail is not None
        assert detail.paragraphs == [
            "Paragraph zero on LDC graduation.",
            "Paragraph one on export diversity.",
        ]

        total, items = store.list_articles(scope="bangladesh", theme="economy_ldc", q="LDC")
        assert total == 1
        assert items[0].id == "art1"


def test_annotations_bounds_explicit_null_theme_cascade_and_export(tmp_path: Path) -> None:
    now = datetime(2026, 12, 4, 4, 0, tzinfo=UTC)
    cfg = load_editorials_config(EDITORIALS_YAML)

    with EditorialStore(tmp_path / "editorials.db") as store:
        manual = store.insert_manual_article(
            source_name="CPD Policy Brief",
            scope="bangladesh",
            language="en",
            title="Fiscal Space and Tax-GDP Ratio",
            author="Dr. Fahmida",
            url="https://example.org/cpd-fiscal",
            published_at=now,
            fetched_at=now,
            word_count=200,
            reading_time_min=1,
            summary="Tax-to-GDP ratio remains below 8 percent.",
            paragraphs=[
                "Bangladesh's tax-to-GDP ratio remains under 8 percent, limiting social spending.",
                "Institutional reform of the National Board of Revenue is urgent.",
            ],
            themes=["economy_ldc", "governance_democracy"],
        )

        # Missing article -> KeyError
        with pytest.raises(KeyError):
            store.create_annotation(
                CreateAnnotationRequest(
                    article_id="missing_id",
                    paragraph_index=0,
                    start_offset=0,
                    end_offset=5,
                    quote_text="Hello",
                    note_type="note",
                )
            )

        # Out-of-bounds paragraph_index or offsets -> ValueError
        with pytest.raises(ValueError):
            store.create_annotation(
                CreateAnnotationRequest(
                    article_id=manual.id,
                    paragraph_index=5,
                    start_offset=0,
                    end_offset=5,
                    quote_text="Hello",
                    note_type="data_stat",
                )
            )
        with pytest.raises(ValueError):
            store.create_annotation(
                CreateAnnotationRequest(
                    article_id=manual.id,
                    paragraph_index=0,
                    start_offset=10,
                    end_offset=999,
                    quote_text="Too long",
                    note_type="data_stat",
                )
            )

        ann1 = store.create_annotation(
            CreateAnnotationRequest(
                article_id=manual.id,
                paragraph_index=0,
                start_offset=0,
                end_offset=49,
                quote_text="Bangladesh's tax-to-GDP ratio remains under 8 per",
                note_type="data_stat",
                theme_id="economy_ldc",
                note_body="Key macro stat for BCS economy essay.",
            ),
            now_utc=now,
        )
        ann2 = store.create_annotation(
            CreateAnnotationRequest(
                article_id=manual.id,
                paragraph_index=1,
                start_offset=0,
                end_offset=20,
                quote_text="Institutional reform",
                note_type="policy_concept",
                theme_id="governance_democracy",
                note_body="Governance angle.",
            ),
            now_utc=now,
        )

        # Omitted theme_id preserves existing theme_id.
        upd_body = store.update_annotation(
            ann2.id,
            PatchAnnotationRequest(note_body="Updated governance note."),
            now_utc=now,
        )
        assert upd_body is not None
        assert upd_body.theme_id == "governance_democracy"
        assert upd_body.note_body == "Updated governance note."

        # Explicit theme_id=None clears theme_id via model_fields_set.
        cleared = store.update_annotation(
            ann2.id,
            PatchAnnotationRequest(theme_id=None),
            now_utc=now,
        )
        assert cleared is not None
        assert cleared.theme_id is None

        notebook_items = store.list_annotations()
        assert len(notebook_items) == 2

        md = render_notebook_markdown(notebook_items, cfg.themes_by_id)
        assert md.startswith("# BCS Essay Notebook\n")
        assert "## Economy, LDC & Development" in md
        assert "### Data & Statistics" in md
        assert "## Untagged / General" in md
        assert md.index("## Economy, LDC & Development") < md.index("## Untagged / General")
        assert '["Fiscal Space and Tax-GDP Ratio"](https://example.org/cpd-fiscal)' in md
        assert f"({now.strftime('%Y-%m-%d')})" in md

        # Cascade delete removes child annotations when parent article is deleted.
        assert store.delete_article(manual.id) is True
        assert store.list_annotations() == []
        assert ann1.id not in [a.id for a in store.list_annotations()]
