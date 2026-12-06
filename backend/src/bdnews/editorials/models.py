"""Domain and REST API models for BCS Editorial Reader & Essay Annotation Studio."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from bdnews.config import Language
from bdnews.editorials.config import EditorialScope
from bdnews.models import SourceStatus

NoteType = Literal["data_stat", "policy_concept", "argument_quote", "vocabulary", "note"]
PriorityTier = Literal["must_read", "high_value", "worth_reading", "skim_later"]
AuthorType = Literal[
    "editorial_board",
    "academic_economist",
    "think_tank_analyst",
    "diplomat_practitioner",
    "journalist_columnist",
    "contributor",
]
AnalyticalMode = Literal[
    "data_policy",
    "geopolitical_brief",
    "institutional_editorial",
    "conceptual_explainer",
    "critical_opinion",
]
BcsPaperFit = Literal[
    "essay",
    "bd_affairs",
    "ir_conceptual",
    "ir_empirical",
    "ir_policy_brief",
]
GradingSource = Literal["heuristic", "llm"]
EditorialVisibility = Literal["shared", "personal"]
UserRole = Literal["member", "admin"]
EditorialSort = Literal[
    "score",
    "newest",
    "bd_relevance",
    "global_influence",
    "analytical_depth",
]


class EditorialThemeMeta(BaseModel):
    """Public metadata for a BCS Essay domain theme."""

    id: str
    label: str
    description: str
    color: str


class EditorialSourceMeta(BaseModel):
    """Per-source metadata and latest sync status surfaced on /api/editorials/meta."""

    id: str
    name: str
    scope: EditorialScope
    language: Language
    enabled: bool
    last_status: str | None = None
    last_articles_found: int = Field(default=0, ge=0)
    last_new_articles: int = Field(default=0, ge=0)
    last_latency_ms: int = Field(default=0, ge=0)
    last_error: str | None = None


class EditorialsMetaResponse(BaseModel):
    """Response model for GET /api/editorials/meta."""

    refreshing: bool
    last_run_at: str | None = None
    last_error: str | None = None
    grading: bool = False
    llm_grading_available: bool = False
    llm_graded_count: int = Field(default=0, ge=0)
    total_articles_count: int = Field(default=0, ge=0)
    last_grade_error: str | None = None
    themes: list[EditorialThemeMeta]
    sources: list[EditorialSourceMeta]


class EditorialGrade(BaseModel):
    """Explainable BCS marks breakdown, priority tier, author voice, and paper fit."""

    total_score: int = Field(ge=0, le=100)
    priority_tier: PriorityTier
    relevance_score: int = Field(ge=0, le=35)
    bd_relevance: int = Field(ge=0, le=100)
    global_influence: int = Field(ge=0, le=100)
    analytical_depth_score: int = Field(ge=0, le=30)
    author_authority_score: int = Field(ge=0, le=15)
    essay_craft_score: int = Field(ge=0, le=20)
    author_type: AuthorType
    author_bio: str | None = None
    analytical_mode: AnalyticalMode
    bcs_papers: list[BcsPaperFit] = Field(default_factory=list)
    verdict: str = ""
    grading_source: GradingSource = "heuristic"
    grading_model: str | None = None
    graded_at: datetime


class EditorialAnnotation(BaseModel):
    """Inline paragraph-anchored annotation on an editorial article."""

    id: str
    article_id: str
    paragraph_index: int = Field(ge=0)
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    quote_text: str
    note_type: NoteType
    theme_id: str | None = None
    note_body: str = ""
    created_at: datetime
    updated_at: datetime


class NotebookAnnotationItem(EditorialAnnotation):
    """Annotation enriched with parent editorial metadata for the Essay Notebook view."""

    article_title: str
    source_name: str
    scope: EditorialScope
    published_at: datetime
    article_url: str | None = None


class EditorialArticleSummary(BaseModel):
    """Editorial article summary returned in list views."""

    id: str
    source_id: str
    source_name: str
    scope: EditorialScope
    language: Language
    url: str | None = None
    title: str
    author: str | None = None
    published_at: datetime
    fetched_at: datetime
    word_count: int = Field(ge=0)
    reading_time_min: int = Field(ge=1)
    summary: str
    themes: list[str] = Field(default_factory=list)
    owner_user_id: str | None = None
    is_personal: bool = False
    is_manual: bool = False
    is_read: bool = False
    is_bookmarked: bool = False
    annotation_count: int = Field(default=0, ge=0)
    grade: EditorialGrade | None = None


class GradeEditorialsRequest(BaseModel):
    """Request body for POST /api/editorials/grade."""

    force_regrade: bool = False
    max_articles: int = Field(default=120, ge=1, le=500)


class EditorialArticleDetail(EditorialArticleSummary):
    """Full editorial article with normalized paragraphs and inline annotations."""

    paragraphs: list[str]
    annotations: list[EditorialAnnotation] = Field(default_factory=list)


class EditorialListResponse(BaseModel):
    """Response model for GET /api/editorials."""

    total: int = Field(ge=0)
    articles: list[EditorialArticleSummary]


class AnnotationListResponse(BaseModel):
    """Response model for GET /api/annotations."""

    total: int = Field(ge=0)
    annotations: list[NotebookAnnotationItem]


class ManualEditorialRequest(BaseModel):
    """Request body for POST /api/editorials/manual."""

    title: str = Field(min_length=1)
    source_name: str = Field(min_length=1)
    scope: EditorialScope
    language: Language | None = None
    url: str | None = None
    author: str | None = None
    published_at: str | None = None
    body_text: str = Field(min_length=1)
    themes: list[str] | None = None
    visibility: EditorialVisibility | None = None


class ImportUrlRequest(BaseModel):
    """Request body for POST /api/editorials/import-url."""

    url: str = Field(min_length=1)
    scope: EditorialScope | None = None
    source_name: str | None = None
    themes: list[str] | None = None
    save: bool = False
    visibility: EditorialVisibility | None = None


class ImportUrlPreviewResponse(BaseModel):
    """Preview response for POST /api/editorials/import-url with save=false."""

    title: str
    source_name: str
    scope: EditorialScope
    language: Language
    url: str
    author: str | None = None
    published_at: datetime
    word_count: int = Field(ge=0)
    reading_time_min: int = Field(ge=1)
    summary: str
    paragraphs: list[str]
    themes: list[str] = Field(default_factory=list)


class PatchEditorialRequest(BaseModel):
    """Request body for PATCH /api/editorials/{article_id}."""

    is_read: bool | None = None
    is_bookmarked: bool | None = None
    themes: list[str] | None = None
    title: str | None = None
    body_markdown: str | None = None


class CreateAnnotationRequest(BaseModel):
    """Request body for POST /api/annotations."""

    article_id: str = Field(min_length=1)
    paragraph_index: int
    start_offset: int
    end_offset: int
    quote_text: str
    note_type: NoteType
    theme_id: str | None = None
    note_body: str = ""


class PatchAnnotationRequest(BaseModel):
    """Request body for PATCH /api/annotations/{annotation_id}."""

    note_type: NoteType | None = None
    theme_id: str | None = None
    note_body: str | None = None


class EditorialSourceRunRecord(BaseModel):
    """Per-source health record for one editorial fetch run."""

    run_id: str
    source_id: str
    status: SourceStatus
    articles_found: int = Field(default=0, ge=0)
    new_articles: int = Field(default=0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    error_message: str | None = None
    checked_at: datetime


class ExtractedEditorial(BaseModel):
    """Result of extracting and normalizing an editorial document."""

    title: str
    author: str | None = None
    published_at: datetime
    paragraphs: list[str]
    word_count: int = Field(ge=0)
    reading_time_min: int = Field(ge=1)
    summary: str
    language: Language
    sitename: str | None = None


class UserProfile(BaseModel):
    """Member profile stored in user_profiles."""

    user_id: str
    email: str
    display_name: str
    bio: str = ""
    study_focus: str = ""
    role: UserRole = "member"
    is_active: bool = True
    created_at: datetime
    updated_at: datetime


class AdminUserSummary(UserProfile):
    """User profile enriched with study artifact counts for the Admin panel."""

    annotations_count: int = Field(default=0, ge=0)
    personal_editorials_count: int = Field(default=0, ge=0)


class PatchProfileRequest(BaseModel):
    """Request body for PATCH /api/auth/profile."""

    display_name: str | None = None
    bio: str | None = None
    study_focus: str | None = None


class PatchAdminUserRequest(BaseModel):
    """Request body for PATCH /api/admin/users/{user_id}."""

    role: UserRole | None = None
    is_active: bool | None = None


class VisitorStudyStateSync(BaseModel):
    """Single article read/bookmark state captured locally by a Visitor."""

    article_id: str = Field(min_length=1)
    is_read: bool = False
    is_bookmarked: bool = False


class SyncVisitorRequest(BaseModel):
    """Batch payload for POST /api/auth/sync-visitor."""

    study_states: list[VisitorStudyStateSync] = Field(default_factory=list)
    annotations: list[CreateAnnotationRequest] = Field(default_factory=list)


class SyncVisitorResponse(BaseModel):
    """Summary of Visitor localStorage items merged into a Member account."""

    synced_study_states: int = Field(default=0, ge=0)
    synced_annotations: int = Field(default=0, ge=0)
    skipped_annotations: int = Field(default=0, ge=0)


class AuthConfigResponse(BaseModel):
    """Runtime authentication mode and Neon Auth discovery config for the frontend."""

    auth_mode: Literal["neon", "local_bypass"]
    neon_auth_url: str | None = None


class AuthMeResponse(BaseModel):
    """Response model for GET /api/auth/me."""

    authenticated: bool
    user: UserProfile | None = None
