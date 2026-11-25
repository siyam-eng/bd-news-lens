"""Tests for configuration loading, validation, and DigestV1 contract models."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from bdnews.config import AppConfig, RankingWeights, load_config
from bdnews.models import DigestV1

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCES_YAML = REPO_ROOT / "config" / "sources.yaml"


def test_load_repo_sources_yaml() -> None:
    cfg = load_config(SOURCES_YAML, env={})

    assert len(cfg.sources) == 18
    assert sum(1 for s in cfg.sources if s.language == "bn") == 10
    assert sum(1 for s in cfg.sources if s.language == "en") == 8

    org_groups = {s.org_group for s in cfg.sources}
    assert len(org_groups) == 17
    assert cfg.sources_by_id["bdnews24_bn"].org_group == "bdnews24"
    assert cfg.sources_by_id["bdnews24_en"].org_group == "bdnews24"

    assert cfg.llm.embedding_model == "gemini-embedding-2"
    assert cfg.llm.embedding_models == ["gemini-embedding-2", "gemini-embedding-001"]
    assert cfg.llm.primary_model == "gemini-4-neon"
    assert cfg.llm.fallback_model == "gemini-4-hydrogen"
    assert len(cfg.llm.analysis_models) == 10
    assert "gemma-4-31b-it" in cfg.llm.analysis_models
    assert "gemma-4-26b-a4b-it" in cfg.llm.analysis_models
    assert cfg.llm.no_llm is False
    assert cfg.llm.api_key is None

    weights = cfg.ranking.weights
    total = (
        weights.breadth
        + weights.diversity
        + weights.prominence
        + weights.recency
        + weights.impact
    )
    assert total == pytest.approx(1.0)


def test_ranking_weights_must_sum_to_one() -> None:
    with pytest.raises(ValidationError, match="sum to 1.0"):
        RankingWeights(breadth=0.50, diversity=0.20, prominence=0.20, recency=0.15, impact=0.10)


def test_rejects_undefined_perspective() -> None:
    raw = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))
    raw["sources"][0]["perspective"] = "nonexistent_bucket"

    with pytest.raises(ValidationError, match="undefined perspective"):
        AppConfig.model_validate(raw)


def test_rejects_duplicate_source_id() -> None:
    raw = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))
    raw["sources"][1]["id"] = raw["sources"][0]["id"]

    with pytest.raises(ValidationError, match="Duplicate source id"):
        AppConfig.model_validate(raw)


def test_org_group_defaults_to_source_id_when_omitted() -> None:
    raw = yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))
    del raw["sources"][0]["org_group"]

    cfg = AppConfig.model_validate(raw)
    assert cfg.sources[0].org_group == cfg.sources[0].id


def test_env_overrides_and_api_key_secret_isolation() -> None:
    secret = "super-secret-gemini-key"
    cfg = load_config(
        SOURCES_YAML,
        env={
            "GEMINI_API_KEY": secret,
            "BDNEWS_NO_LLM": "1",
            "BDNEWS_PRIMARY_MODEL": "gemini-4-carbon",
            "BDNEWS_FALLBACK_MODEL": "gemini-3.8-flash",
        },
    )

    assert cfg.llm.api_key == secret
    assert cfg.llm.no_llm is True
    assert cfg.llm.primary_model == "gemini-4-carbon"
    assert cfg.llm.fallback_model == "gemini-3.8-flash"
    assert cfg.llm.analysis_models[:2] == ["gemini-4-carbon", "gemini-3.8-flash"]

    cfg_list = load_config(
        SOURCES_YAML,
        env={
            "BDNEWS_EMBEDDING_MODELS": "gemini-embedding-001",
            "BDNEWS_ANALYSIS_MODELS": "gemma-4-31b-it, gemini-3.6-flash",
        },
    )
    assert cfg_list.llm.embedding_models == ["gemini-embedding-001"]
    assert cfg_list.llm.embedding_model == "gemini-embedding-001"
    assert cfg_list.llm.analysis_models == ["gemma-4-31b-it", "gemini-3.6-flash"]
    assert cfg_list.llm.primary_model == "gemma-4-31b-it"
    assert cfg_list.llm.fallback_model == "gemini-3.6-flash"

    dumped_dict = cfg.model_dump()
    assert "api_key" not in dumped_dict["llm"]
    assert secret not in cfg.model_dump_json()
    assert secret not in repr(cfg)
    assert secret not in repr(cfg.llm)


def test_digest_v1_round_trip_matches_spec_shape() -> None:
    payload = {
        "schema_version": 1,
        "generated_at": "2026-11-25T08:45:00Z",
        "generated_at_bst": "2026-11-25 14:45 BDT",
        "llm_mode": "full",
        "models_used": {
            "embedding": "gemini-embedding-2",
            "analysis": "gemini-4-neon",
        },
        "stats": {
            "sources_total": 18,
            "sources_synced": 16,
            "articles_in_window": 412,
            "stories_total": 94,
            "stories_analyzed": 28,
            "blindspots_count": 6,
            "api_calls_made": 4,
            "cache_hits": 19,
        },
        "perspectives_meta": {
            "mainstream_liberal": {
                "label_en": "Mainstream Civic",
                "label_bn": "মূলধারা (নাগরিক)",
                "color": "#2563eb",
            }
        },
        "source_health": [
            {
                "source_id": "prothom_alo",
                "name": "Prothom Alo",
                "name_bn": "প্রথম আলো",
                "language": "bn",
                "perspective": "mainstream_liberal",
                "status": "ok",
                "articles_found": 28,
                "new_articles": 6,
                "latency_ms": 420,
                "error_message": None,
            }
        ],
        "stories": [
            {
                "cluster_id": "c_8f41b2c9d012",
                "rank": 1,
                "importance_score": 87.4,
                "score_breakdown": {
                    "breadth": 31.2,
                    "diversity": 18.5,
                    "prominence": 17.8,
                    "recency": 12.9,
                    "impact": 7.0,
                },
                "topic": "Economy",
                "is_blindspot": False,
                "blindspot_type": None,
                "blindspot_label_en": None,
                "blindspot_label_bn": None,
                "headline_en": "Central bank tightens policy rate amid inflation pressure",
                "headline_bn": "মূল্যস্ফীতির চাপে নীতি সুদহার বাড়াল বাংলাদেশ ব্যাংক",
                "summary_en": "Bangladesh Bank raised its policy rate by 50 bps on Wednesday.",
                "summary_bn": "বুধবার নীতি সুদহার ৫০ বেসিস পয়েন্ট বাড়িয়েছে বাংলাদেশ ব্যাংক।",
                "framing_en": ["Prothom Alo highlights household food inflation targets."],
                "framing_bn": ["প্রথম আলো মূল্যস্ফীতি নিয়ন্ত্রণের দিকটি সামনে এনেছে।"],
                "latest_published_at": "2026-11-25T08:15:00Z",
                "coverage": {
                    "article_count": 1,
                    "unique_orgs": 1,
                    "bangla_count": 1,
                    "english_count": 0,
                    "by_perspective": {"mainstream_liberal": 1},
                },
                "articles": [
                    {
                        "id": "a19d0f2a31c90b11",
                        "source_id": "prothom_alo",
                        "source_name": "Prothom Alo",
                        "source_name_bn": "প্রথম আলো",
                        "language": "bn",
                        "perspective": "mainstream_liberal",
                        "title": "মূল্যস্ফীতি কমাতে নীতি সুদহার আরও বাড়াল বাংলাদেশ ব্যাংক",
                        "snippet": "খাদ্য ও নিত্যপণ্যের বাজার নিয়ন্ত্রণে আনতে বুধবার নতুন মুদ্রানীতি...",
                        "url": "https://www.prothomalo.com/business/policy-rate",
                        "published_at": "2026-11-25T08:10:00Z",
                        "homepage_rank": 1,
                    }
                ],
            }
        ],
    }

    digest = DigestV1.model_validate(payload)
    round_tripped = DigestV1.model_validate_json(digest.model_dump_json())
    assert round_tripped == digest
    assert round_tripped.stories[0].importance_score == pytest.approx(87.4)
