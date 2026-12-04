"""Configuration loading and validation for BCS Editorial Reader."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from bdnews.config import Language

EditorialScope = Literal["bangladesh", "international"]
EditorialSourceKind = Literal["rss", "html"]

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class EditorialSettings(BaseModel):
    """Global ingestion and extraction settings for editorials."""

    min_word_count: int = Field(default=180, ge=1)
    max_articles_per_source: int = Field(default=10, ge=1, le=50)
    polite_delay_seconds: float = Field(default=0.4, ge=0.0)
    timeout_seconds: float = Field(default=20.0, gt=0.0)


class EditorialThemeConfig(BaseModel):
    """BCS Essay domain metadata and keyword rules."""

    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    description: str = ""
    color: str
    keywords: list[str] = Field(default_factory=list)

    @field_validator("color")
    @classmethod
    def validate_hex_color(cls, value: str) -> str:
        if not _HEX_COLOR_RE.fullmatch(value):
            raise ValueError(f"Color must be a 6-digit hex code (#RRGGBB), got {value!r}")
        return value.lower()

    @field_validator("keywords")
    @classmethod
    def clean_keywords(cls, values: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for raw in values:
            cleaned = str(raw).strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                out.append(cleaned)
        return out


class EditorialSourceConfig(BaseModel):
    """Configuration for a single editorial/opinion source."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    scope: EditorialScope
    language: Language = "en"
    kind: EditorialSourceKind
    enabled: bool = True
    rss_url: str | None = None
    section_url: str | None = None
    link_selector: str | None = None
    url_include_pattern: str | None = None
    prefer_rss_content: bool = False

    @field_validator("rss_url", "section_url")
    @classmethod
    def validate_http_url(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(("http://", "https://")):
            raise ValueError(f"URL must use http:// or https://, got {value!r}")
        return value

    @model_validator(mode="after")
    def validate_kind_endpoints(self) -> EditorialSourceConfig:
        if not self.enabled:
            return self
        if self.kind == "rss" and not self.rss_url:
            raise ValueError(f"Enabled RSS editorial source {self.id!r} requires rss_url")
        if self.kind == "html":
            if not self.section_url:
                raise ValueError(f"Enabled HTML editorial source {self.id!r} requires section_url")
            if not self.link_selector or not self.link_selector.strip():
                raise ValueError(
                    f"Enabled HTML editorial source {self.id!r} requires link_selector"
                )
        return self


class EditorialsConfig(BaseModel):
    """Validated root configuration loaded from config/editorials.yaml."""

    settings: EditorialSettings = Field(default_factory=EditorialSettings)
    themes: list[EditorialThemeConfig] = Field(default_factory=list)
    sources: list[EditorialSourceConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_ids(self) -> EditorialsConfig:
        seen_themes: set[str] = set()
        for theme in self.themes:
            if theme.id in seen_themes:
                raise ValueError(f"Duplicate editorial theme id detected: {theme.id!r}")
            seen_themes.add(theme.id)

        seen_sources: set[str] = set()
        for source in self.sources:
            if source.id in seen_sources:
                raise ValueError(f"Duplicate editorial source id detected: {source.id!r}")
            seen_sources.add(source.id)

        return self

    @property
    def themes_by_id(self) -> dict[str, EditorialThemeConfig]:
        """Return a lookup map from theme ID to EditorialThemeConfig."""
        return {theme.id: theme for theme in self.themes}

    @property
    def sources_by_id(self) -> dict[str, EditorialSourceConfig]:
        """Return a lookup map from source ID to EditorialSourceConfig."""
        return {source.id: source for source in self.sources}


def load_editorials_config(path: Path) -> EditorialsConfig:
    """Load and validate EditorialsConfig from a YAML file."""
    raw_text = path.read_text(encoding="utf-8")
    raw_data = yaml.safe_load(raw_text)
    if not isinstance(raw_data, dict):
        raise ValueError(f"Editorials config file {path} must parse to a YAML mapping")
    return EditorialsConfig.model_validate(raw_data)
