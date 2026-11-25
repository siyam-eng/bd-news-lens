"""Configuration loading and validation for BD News Lens."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

Language = Literal["bn", "en"]
Category = Literal[
    "bangla_daily",
    "english_daily",
    "business",
    "online_portal",
    "state_wire",
    "independent",
]

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}


DEFAULT_EMBEDDING_MODELS: list[str] = [
    "gemini-embedding-2",
    "gemini-embedding-001",
]
DEFAULT_ANALYSIS_MODELS: list[str] = [
    "gemini-4-neon",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemma-4-31b-it",
    "gemma-4-26b-a4b-it",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
]


def _dedupe_nonempty(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


class LLMConfig(BaseModel):
    """Gemini/Gemma multi-model cascade, batching, and quota degradation settings."""

    embedding_models: list[str] = Field(
        default_factory=lambda: list(DEFAULT_EMBEDDING_MODELS), min_length=1
    )
    analysis_models: list[str] = Field(
        default_factory=lambda: list(DEFAULT_ANALYSIS_MODELS), min_length=1
    )
    embedding_model: str = "gemini-embedding-2"
    primary_model: str = "gemini-4-neon"
    fallback_model: str = "gemini-4-hydrogen"
    max_clusters_to_analyze: int = Field(default=25, ge=1)
    max_blindspots_to_analyze: int = Field(default=5, ge=0)
    batch_size: int = Field(default=6, ge=1)
    timeout_seconds: int = Field(default=45, ge=1)
    embedding_similarity_threshold: float = Field(default=0.78, gt=0.0, le=1.0)
    api_key: str | None = Field(default=None, exclude=True, repr=False)
    no_llm: bool = False

    @model_validator(mode="after")
    def sync_legacy_and_cascade_fields(self) -> LLMConfig:
        fields = self.model_fields_set

        if "embedding_models" in fields:
            emb = _dedupe_nonempty(self.embedding_models)
            if "embedding_model" in fields and self.embedding_model.strip():
                emb = _dedupe_nonempty([self.embedding_model, *emb])
            self.embedding_models = emb or list(DEFAULT_EMBEDDING_MODELS)
        elif "embedding_model" in fields and self.embedding_model.strip():
            self.embedding_models = [self.embedding_model.strip()]
        else:
            self.embedding_models = list(DEFAULT_EMBEDDING_MODELS)
        self.embedding_model = self.embedding_models[0]

        if "analysis_models" in fields:
            ana = _dedupe_nonempty(self.analysis_models)
            prefix: list[str] = []
            if "primary_model" in fields and self.primary_model.strip():
                prefix.append(self.primary_model.strip())
            if "fallback_model" in fields and self.fallback_model.strip():
                prefix.append(self.fallback_model.strip())
            self.analysis_models = _dedupe_nonempty([*prefix, *ana]) or list(
                DEFAULT_ANALYSIS_MODELS
            )
        elif "primary_model" in fields or "fallback_model" in fields:
            explicit: list[str] = []
            if "primary_model" in fields and self.primary_model.strip():
                explicit.append(self.primary_model.strip())
            elif "fallback_model" in fields:
                explicit.append("gemini-4-neon")
            if "fallback_model" in fields and self.fallback_model.strip():
                explicit.append(self.fallback_model.strip())
            self.analysis_models = _dedupe_nonempty(explicit) or list(DEFAULT_ANALYSIS_MODELS)
        else:
            self.analysis_models = list(DEFAULT_ANALYSIS_MODELS)

        self.primary_model = self.analysis_models[0]
        self.fallback_model = (
            self.analysis_models[1] if len(self.analysis_models) > 1 else self.analysis_models[0]
        )
        return self


class RankingWeights(BaseModel):
    """Relative weights for the five importance scoring signals (must sum to 1.0)."""

    breadth: float = Field(default=0.35, ge=0.0, le=1.0)
    diversity: float = Field(default=0.20, ge=0.0, le=1.0)
    prominence: float = Field(default=0.20, ge=0.0, le=1.0)
    recency: float = Field(default=0.15, ge=0.0, le=1.0)
    impact: float = Field(default=0.10, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_sum(self) -> RankingWeights:
        total = self.breadth + self.diversity + self.prominence + self.recency + self.impact
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Ranking weights must sum to 1.0, got {total:.6f}")
        return self


class RankingConfig(BaseModel):
    """Rolling window, decay, burst, and demotion parameters for story ranking."""

    active_window_hours: int = Field(default=36, ge=1)
    weights: RankingWeights = Field(default_factory=RankingWeights)
    recency_half_life_hours: float = Field(default=12.0, gt=0.0)
    burst_window_hours: float = Field(default=2.0, gt=0.0)
    burst_min_sources: int = Field(default=3, ge=1)
    low_value_multiplier: float = Field(default=0.55, gt=0.0, le=1.0)


class PerspectiveMeta(BaseModel):
    """Display metadata for an editorial/institutional perspective bucket."""

    label_en: str = Field(min_length=1)
    label_bn: str = Field(min_length=1)
    color: str

    @field_validator("color")
    @classmethod
    def validate_hex_color(cls, value: str) -> str:
        if not _HEX_COLOR_RE.fullmatch(value):
            raise ValueError(f"Color must be a 6-digit hex code (#RRGGBB), got {value!r}")
        return value.lower()


class HomepageSelectors(BaseModel):
    """CSS selector configuration for extracting front-page leads."""

    headline_links: str = Field(default="h1 a, h2 a, h3 a", min_length=1)
    max_leads: int = Field(default=15, ge=1, le=50)


class SourceConfig(BaseModel):
    """Configuration for a single news portal feed."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    name_bn: str = Field(min_length=1)
    org_group: str = ""
    language: Language
    category: Category
    perspective: str = Field(min_length=1)
    weight: float = Field(default=1.0, ge=0.1, le=3.0)
    enabled: bool = True
    rss_urls: list[str] = Field(default_factory=list)
    homepage_url: str | None = None
    homepage_selectors: HomepageSelectors = Field(default_factory=HomepageSelectors)
    fetch_lead_snippet: bool = True

    @field_validator("rss_urls")
    @classmethod
    def validate_rss_urls(cls, urls: list[str]) -> list[str]:
        for url in urls:
            if not url.startswith(("http://", "https://")):
                raise ValueError(f"RSS URL must use http:// or https://, got {url!r}")
        return urls

    @field_validator("homepage_url")
    @classmethod
    def validate_homepage_url(cls, url: str | None) -> str | None:
        if url is not None and not url.startswith(("http://", "https://")):
            raise ValueError(f"Homepage URL must use http:// or https://, got {url!r}")
        return url

    @model_validator(mode="after")
    def finalize_defaults_and_endpoints(self) -> SourceConfig:
        if not self.org_group.strip():
            self.org_group = self.id
        if self.enabled and not self.rss_urls and not self.homepage_url:
            raise ValueError(
                f"Enabled source {self.id!r} must configure at least one RSS URL or homepage_url"
            )
        return self


class AppConfig(BaseModel):
    """Validated root configuration loaded from sources.yaml and environment."""

    llm: LLMConfig = Field(default_factory=LLMConfig)
    ranking: RankingConfig = Field(default_factory=RankingConfig)
    perspectives: dict[str, PerspectiveMeta]
    sources: list[SourceConfig]

    @model_validator(mode="after")
    def validate_cross_references(self) -> AppConfig:
        if not self.perspectives:
            raise ValueError("At least one perspective bucket must be defined")
        if not self.sources:
            raise ValueError("At least one news source must be defined")

        seen_ids: set[str] = set()
        for source in self.sources:
            if source.id in seen_ids:
                raise ValueError(f"Duplicate source id detected: {source.id!r}")
            seen_ids.add(source.id)
            if source.perspective not in self.perspectives:
                raise ValueError(
                    f"Source {source.id!r} references undefined perspective {source.perspective!r}"
                )
        return self

    @property
    def sources_by_id(self) -> dict[str, SourceConfig]:
        """Return a lookup map from source ID to SourceConfig."""
        return {source.id: source for source in self.sources}


def load_config(path: Path, env: Mapping[str, str] | None = None) -> AppConfig:
    """Load, apply environment overrides, and validate AppConfig from YAML."""
    raw_text = path.read_text(encoding="utf-8")
    raw_data = yaml.safe_load(raw_text)
    if not isinstance(raw_data, dict):
        raise ValueError(f"Config file {path} must parse to a YAML mapping")

    data = dict(raw_data)
    llm_data = dict(data.get("llm") or {})

    environ = os.environ if env is None else env

    api_key = environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        llm_data["api_key"] = api_key

    no_llm_raw = environ.get("BDNEWS_NO_LLM", "").strip().lower()
    if no_llm_raw in _TRUE_VALUES:
        llm_data["no_llm"] = True
    elif no_llm_raw in _FALSE_VALUES:
        llm_data["no_llm"] = False

    embed_list_override = environ.get("BDNEWS_EMBEDDING_MODELS", "").strip()
    if embed_list_override:
        llm_data["embedding_models"] = [
            m.strip() for m in embed_list_override.split(",") if m.strip()
        ]

    analysis_list_override = environ.get("BDNEWS_ANALYSIS_MODELS", "").strip()
    if analysis_list_override:
        llm_data["analysis_models"] = [
            m.strip() for m in analysis_list_override.split(",") if m.strip()
        ]

    primary_override = environ.get("BDNEWS_PRIMARY_MODEL", "").strip()
    if primary_override:
        llm_data["primary_model"] = primary_override

    fallback_override = environ.get("BDNEWS_FALLBACK_MODEL", "").strip()
    if fallback_override:
        llm_data["fallback_model"] = fallback_override

    data["llm"] = llm_data
    return AppConfig.model_validate(data)
