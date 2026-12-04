"""Tests for config/editorials.yaml loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from bdnews.editorials.config import EditorialsConfig, load_editorials_config

REPO_ROOT = Path(__file__).resolve().parents[2]
EDITORIALS_YAML = REPO_ROOT / "config" / "editorials.yaml"


def test_load_repo_editorials_yaml() -> None:
    cfg = load_editorials_config(EDITORIALS_YAML)

    assert cfg.settings.min_word_count == 180
    assert cfg.settings.max_articles_per_source == 10
    assert cfg.settings.polite_delay_seconds == pytest.approx(0.4)
    assert cfg.settings.timeout_seconds == pytest.approx(20.0)

    assert len(cfg.themes) == 6
    assert set(cfg.themes_by_id.keys()) == {
        "economy_ldc",
        "governance_democracy",
        "climate_environment",
        "social_youth_digital",
        "geopolitics_ir",
        "history_culture",
    }

    assert len(cfg.sources) == 11
    assert sum(1 for s in cfg.sources if s.scope == "bangladesh") == 5
    assert sum(1 for s in cfg.sources if s.scope == "international") == 6
    assert cfg.sources_by_id["crisis_group"].prefer_rss_content is True
    assert cfg.sources_by_id["dhaka_tribune_opinion"].kind == "html"


def test_rejects_duplicate_theme_and_source_ids() -> None:
    raw = yaml.safe_load(EDITORIALS_YAML.read_text(encoding="utf-8"))
    raw["themes"][1]["id"] = raw["themes"][0]["id"]
    with pytest.raises(ValidationError, match="Duplicate editorial theme id"):
        EditorialsConfig.model_validate(raw)

    raw = yaml.safe_load(EDITORIALS_YAML.read_text(encoding="utf-8"))
    raw["sources"][1]["id"] = raw["sources"][0]["id"]
    with pytest.raises(ValidationError, match="Duplicate editorial source id"):
        EditorialsConfig.model_validate(raw)


def test_rejects_missing_endpoints_for_enabled_sources() -> None:
    with pytest.raises(ValidationError, match="requires rss_url"):
        EditorialsConfig.model_validate(
            {
                "sources": [
                    {
                        "id": "bad_rss",
                        "name": "Bad RSS",
                        "scope": "bangladesh",
                        "kind": "rss",
                        "enabled": True,
                    }
                ]
            }
        )

    with pytest.raises(ValidationError, match="requires link_selector"):
        EditorialsConfig.model_validate(
            {
                "sources": [
                    {
                        "id": "bad_html",
                        "name": "Bad HTML",
                        "scope": "international",
                        "kind": "html",
                        "section_url": "https://example.com/opinion",
                        "enabled": True,
                    }
                ]
            }
        )


def test_empty_default_editorials_config_is_valid() -> None:
    cfg = EditorialsConfig()
    assert cfg.themes == []
    assert cfg.sources == []
