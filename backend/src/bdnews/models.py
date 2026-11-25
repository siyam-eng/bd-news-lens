"""Domain models and digest.json v1 export contract for BD News Lens."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from bdnews.config import Language, PerspectiveMeta

TopicLiteral = Literal[
    "Politics",
    "Governance",
    "Economy",
    "Foreign Affairs",
    "Law & Order",
    "Society",
    "Tech & Education",
    "Sports",
    "Other",
]
SourceStatus = Literal["ok", "partial", "timeout", "blocked", "parse_error", "disabled"]
LLMMode = Literal["full", "fallback_model", "no_llm"]
BlindspotType = Literal["single_perspective", "bangla_only", "english_only"]
PipelineStage = Literal[
    "idle",
    "ingesting",
    "clustering",
    "ranking",
    "analyzing",
    "exporting",
]


class NormalizedArticle(BaseModel):
    """Canonicalized news item stored in SQLite and clustered across outlets."""

    id: str
    source_id: str
    org_group: str
    language: Language
    url: str
    title: str
    snippet: str = ""
    section: str | None = None
    homepage_rank: int | None = Field(default=None, ge=1)
    published_at: datetime
    fetched_at: datetime
    last_seen_at: datetime | None = None


class SourceRunRecord(BaseModel):
    """Per-source health and HTTP validator record for one pipeline run."""

    run_id: str
    source_id: str
    status: SourceStatus
    articles_found: int = Field(default=0, ge=0)
    new_articles: int = Field(default=0, ge=0)
    etag: str | None = None
    last_modified: str | None = None
    latency_ms: int = Field(default=0, ge=0)
    error_message: str | None = None
    checked_at: datetime


class Cluster(BaseModel):
    """Group of articles describing the same underlying news event."""

    cluster_id: str
    articles: list[NormalizedArticle]

    @property
    def cluster_hash(self) -> str:
        """Return deterministic SHA-256 over sorted member article IDs."""
        joined = "|".join(sorted(article.id for article in self.articles))
        return hashlib.sha256(joined.encode("utf-8")).hexdigest()


class ScoreBreakdown(BaseModel):
    """Five transparent sub-scores that combine into importance_score."""

    breadth: float = Field(ge=0.0, le=35.0)
    diversity: float = Field(ge=0.0, le=20.0)
    prominence: float = Field(ge=0.0, le=20.0)
    recency: float = Field(ge=0.0, le=15.0)
    impact: float = Field(ge=0.0, le=10.0)


class RankedCluster(BaseModel):
    """Scored story cluster with deterministic Blindspot classification."""

    cluster: Cluster
    importance_score: float = Field(ge=0.0, le=100.0)
    score_breakdown: ScoreBreakdown
    is_blindspot: bool = False
    blindspot_type: BlindspotType | None = None
    blindspot_label_en: str | None = None
    blindspot_label_bn: str | None = None


class ClusterAnalysisItem(BaseModel):
    """Structured Gemini analysis payload for a single story cluster."""

    cluster_id: str
    headline_en: str = Field(description="Concise, neutral English headline (<= 14 words)")
    headline_bn: str = Field(description="Natural journalistic Bangla headline (<= 14 words)")
    summary_en: str = Field(description="2 factual sentences summarizing the event and key figures")
    summary_bn: str = Field(description="Natural Bangla 2-sentence factual summary")
    topic: TopicLiteral
    significance: int = Field(ge=1, le=5)
    is_low_value: bool
    framing_en: list[str] = Field(
        description=(
            "2-3 concrete bullets citing named outlets and how their angles/headlines differ"
        )
    )
    framing_bn: list[str] = Field(
        description="2-3 concrete Bangla bullets citing the named outlets and framing differences"
    )


class DigestModelsUsed(BaseModel):
    """Gemini model identifiers used during digest generation."""

    embedding: str | None = None
    analysis: str | None = None


class DigestStats(BaseModel):
    """Run summary counters surfaced in the dashboard and workflow checks."""

    sources_total: int = Field(ge=0)
    sources_synced: int = Field(ge=0)
    articles_in_window: int = Field(ge=0)
    stories_total: int = Field(ge=0)
    stories_analyzed: int = Field(ge=0)
    blindspots_count: int = Field(ge=0)
    api_calls_made: int = Field(ge=0)
    cache_hits: int = Field(ge=0)


class StoryCoverage(BaseModel):
    """Outlet, language, and perspective breakdown for one story cluster."""

    article_count: int = Field(ge=1)
    unique_orgs: int = Field(ge=1)
    bangla_count: int = Field(ge=0)
    english_count: int = Field(ge=0)
    by_perspective: dict[str, int]


class DigestArticleItem(BaseModel):
    """Public source article metadata included inside a story's sources drawer."""

    id: str
    source_id: str
    source_name: str
    source_name_bn: str
    language: Language
    perspective: str
    title: str
    snippet: str
    url: str
    published_at: datetime
    homepage_rank: int | None = Field(default=None, ge=1)


class SourceHealthItem(BaseModel):
    """Per-portal sync health exposed to the UI HealthModal."""

    source_id: str
    name: str
    name_bn: str
    language: Language
    perspective: str
    status: SourceStatus
    articles_found: int = Field(ge=0)
    new_articles: int = Field(ge=0)
    latency_ms: int = Field(ge=0)
    error_message: str | None = None


class StoryItem(BaseModel):
    """Complete serialized story cluster card exported to digest.json."""

    cluster_id: str
    rank: int = Field(ge=1)
    importance_score: float = Field(ge=0.0, le=100.0)
    score_breakdown: ScoreBreakdown
    topic: TopicLiteral
    is_blindspot: bool
    blindspot_type: BlindspotType | None = None
    blindspot_label_en: str | None = None
    blindspot_label_bn: str | None = None
    headline_en: str | None = None
    headline_bn: str | None = None
    summary_en: str | None = None
    summary_bn: str | None = None
    framing_en: list[str] = Field(default_factory=list)
    framing_bn: list[str] = Field(default_factory=list)
    latest_published_at: datetime
    coverage: StoryCoverage
    articles: list[DigestArticleItem]


class DigestV1(BaseModel):
    """Root schema v1 contract consumed identically in local and static modes."""

    schema_version: Literal[1] = 1
    generated_at: datetime
    generated_at_bst: str
    llm_mode: LLMMode
    models_used: DigestModelsUsed
    stats: DigestStats
    perspectives_meta: dict[str, PerspectiveMeta]
    source_health: list[SourceHealthItem]
    stories: list[StoryItem]
