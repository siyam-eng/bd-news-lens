"""FastAPI router for BCS Editorial Reader & Essay Annotation Studio."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, HTTPException, Query, Response

from bdnews.auth import AdminUser, AuthService, MemberUser, OptionalUser
from bdnews.config import Language
from bdnews.editorials.config import (
    EditorialsConfig,
    EditorialScope,
    load_editorials_config,
)
from bdnews.editorials.exporter import render_notebook_markdown
from bdnews.editorials.extractor import (
    detect_editorial_language,
    normalize_paragraph,
    split_into_paragraphs,
    strip_markdown_block,
    strip_markdown_paragraphs,
)
from bdnews.editorials.fetcher import (
    EmptyExtractionError,
    UpstreamFetchError,
    fetch_all_editorial_sources,
    fetch_and_extract_url,
)
from bdnews.editorials.grader import grade_editorials_with_llm
from bdnews.editorials.models import (
    AnalyticalMode,
    AnnotationListResponse,
    AuthorType,
    BcsPaperFit,
    CreateAnnotationRequest,
    EditorialAnnotation,
    EditorialArticleDetail,
    EditorialListResponse,
    EditorialsMetaResponse,
    EditorialSort,
    EditorialSourceMeta,
    EditorialSourceRunRecord,
    EditorialThemeMeta,
    GradeEditorialsRequest,
    ImportUrlPreviewResponse,
    ImportUrlRequest,
    ManualEditorialRequest,
    NoteType,
    PatchAnnotationRequest,
    PatchEditorialRequest,
    PriorityTier,
    UserProfile,
)
from bdnews.editorials.storage import EditorialStore
from bdnews.editorials.tagger import tag_editorial
from bdnews.ingest.normalize import (
    article_id_for_url,
    canonicalize_url,
    parse_published_at,
    truncate_snippet,
)
from bdnews.pipeline.genai_client import CooldownStore
from bdnews.pipeline.genai_client import (
    resolve_llm_settings as resolve_shared_llm_settings,
)

DHAKA_TZ = ZoneInfo("Asia/Dhaka")


@dataclass
class _EditorialsState:
    refreshing: bool = False
    last_run_at: str | None = None
    last_error: str | None = None
    grading: bool = False
    last_grade_error: str | None = None


class EditorialsController:
    """Owns the EditorialStore, single-flight refresh/grade locks, and background tasks."""

    def __init__(
        self,
        *,
        config_path: Path | None,
        db_path: Path,
        llm_config_path: Path | None = None,
        fetch_fn: Callable[..., Any] | None = None,
        grade_fn: Callable[..., Any] | None = None,
        cooldown_store: CooldownStore | None = None,
        database_url: str | None = None,
        unpooled_url: str | None = None,
    ) -> None:
        self.config_path = config_path
        self.llm_config_path = llm_config_path
        self.store = EditorialStore(
            db_path,
            database_url=database_url,
            unpooled_url=unpooled_url,
        )
        self.cooldown_store: CooldownStore = cooldown_store or self.store
        self.lock = asyncio.Lock()
        self.state = _EditorialsState()
        self.background_tasks: set[asyncio.Task[Any]] = set()
        self._fetch_fn = fetch_fn or fetch_all_editorial_sources
        self._grade_fn = grade_fn
        self._meta_lock = threading.Lock()
        self._meta_cache_ttl = 15.0
        self._meta_cache: (
            tuple[float, dict[str, EditorialSourceRunRecord], tuple[int, int]] | None
        ) = None

        persisted_last = self.store.get_last_run_at()
        if persisted_last is not None:
            self.state.last_run_at = persisted_last.astimezone(DHAKA_TZ).isoformat(
                timespec="seconds"
            )

    def invalidate_meta_cache(self) -> None:
        with self._meta_lock:
            self._meta_cache = None

    def get_meta_snapshot(self) -> tuple[dict[str, EditorialSourceRunRecord], tuple[int, int]]:
        """Return (latest_runs, grading_stats) with a short TTL cache to avoid 2 extra RTTs."""
        now = time.monotonic()
        with self._meta_lock:
            cached = self._meta_cache
            if (
                cached is not None
                and not self.state.refreshing
                and not self.state.grading
                and (now - cached[0]) < self._meta_cache_ttl
            ):
                return (cached[1], cached[2])

        latest_runs = self.store.get_latest_source_runs()
        grading_stats = self.store.get_grading_stats()
        with self._meta_lock:
            self._meta_cache = (time.monotonic(), latest_runs, grading_stats)
        return (latest_runs, grading_stats)

    def load_cfg(self) -> EditorialsConfig:
        if self.config_path is None:
            return EditorialsConfig()
        return load_editorials_config(self.config_path)

    def resolve_llm_settings(self) -> tuple[str | None, list[str], int]:
        """Resolve (api_key, analysis_models, timeout_seconds) from sources config & env."""
        return resolve_shared_llm_settings(self.llm_config_path)

    async def _run_grading_pass(self, *, force_regrade: bool, max_articles: int) -> None:
        api_key, models, timeout_s = self.resolve_llm_settings()
        if self._grade_fn is not None:
            if inspect.iscoroutinefunction(self._grade_fn):
                await self._grade_fn(
                    self.store,
                    api_key=api_key,
                    models=models,
                    timeout_seconds=timeout_s,
                    force_regrade=force_regrade,
                    max_articles=max_articles,
                )
            else:
                await asyncio.to_thread(
                    self._grade_fn,
                    self.store,
                    api_key=api_key,
                    models=models,
                    timeout_seconds=timeout_s,
                    force_regrade=force_regrade,
                    max_articles=max_articles,
                )
            return

        if not api_key:
            return
        await asyncio.to_thread(
            grade_editorials_with_llm,
            self.store,
            api_key=api_key,
            models=models,
            timeout_seconds=timeout_s,
            max_articles=max_articles,
            force_regrade=force_regrade,
            cooldown_store=self.cooldown_store,
        )

    async def _execute_refresh(self) -> None:
        async with self.lock:
            self.state.refreshing = True
            self.state.last_error = None
            try:
                cfg = self.load_cfg()
                if inspect.iscoroutinefunction(self._fetch_fn):
                    await self._fetch_fn(cfg, self.store)
                else:
                    await asyncio.to_thread(self._fetch_fn, cfg, self.store)
                self.state.last_run_at = datetime.now(DHAKA_TZ).isoformat(timespec="seconds")

                # Deep-grade any newly fetched editorials if an API key is configured.
                api_key, _, _ = self.resolve_llm_settings()
                needs_llm = bool(self.store.list_articles_for_llm_grading(limit=1))
                if (api_key or self._grade_fn is not None) and needs_llm:
                    self.state.grading = True
                    self.state.last_grade_error = None
                    try:
                        await self._run_grading_pass(force_regrade=False, max_articles=40)
                    except Exception as grade_exc:
                        self.state.last_grade_error = str(grade_exc)
                    finally:
                        self.state.grading = False
            except Exception as exc:
                self.state.last_error = str(exc)
            finally:
                self.state.refreshing = False
                self.invalidate_meta_cache()

    async def _execute_grade(self, *, force_regrade: bool, max_articles: int) -> None:
        async with self.lock:
            self.state.grading = True
            self.state.last_grade_error = None
            try:
                await self._run_grading_pass(
                    force_regrade=force_regrade, max_articles=max_articles
                )
            except Exception as exc:
                self.state.last_grade_error = str(exc)
            finally:
                self.state.grading = False
                self.invalidate_meta_cache()

    def spawn_refresh(self) -> asyncio.Task[Any]:
        task = asyncio.create_task(self._execute_refresh())
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    def spawn_grade(self, *, force_regrade: bool, max_articles: int) -> asyncio.Task[Any]:
        task = asyncio.create_task(
            self._execute_grade(force_regrade=force_regrade, max_articles=max_articles)
        )
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    async def shutdown(self) -> None:
        for task in list(self.background_tasks):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self.store.close()


def _resolve_editorial_owner(
    user: UserProfile, requested_visibility: str | None
) -> str | None:
    """Resolve owner_user_id (None = Shared, user_id = Personal) and enforce role rules."""
    if requested_visibility == "shared":
        if user.role != "admin":
            raise HTTPException(
                status_code=403,
                detail="Only Admins can publish Shared Editorials",
            )
        return None
    if requested_visibility == "personal":
        return user.user_id
    return None if user.role == "admin" else user.user_id


def create_editorials_router(
    controller: EditorialsController,
    auth_service: AuthService | None = None,
) -> APIRouter:
    """Create the FastAPI APIRouter exposing /api/editorials and /api/annotations endpoints."""
    router = APIRouter(prefix="/api", tags=["editorials"])
    store = controller.store
    _ = auth_service

    @router.get("/editorials/meta", response_model=EditorialsMetaResponse)
    def get_editorials_meta(user: OptionalUser) -> EditorialsMetaResponse:
        cfg = controller.load_cfg()
        is_admin = user is not None and user.role == "admin"
        latest_runs, (llm_graded_count, total_articles_count) = controller.get_meta_snapshot()
        themes = [
            EditorialThemeMeta(
                id=t.id,
                label=t.label,
                description=t.description,
                color=t.color,
            )
            for t in cfg.themes
        ]
        sources: list[EditorialSourceMeta] = []
        for src in cfg.sources:
            rec = latest_runs.get(src.id) if is_admin else None
            sources.append(
                EditorialSourceMeta(
                    id=src.id,
                    name=src.name,
                    scope=src.scope,
                    language=src.language,
                    enabled=src.enabled,
                    last_status=rec.status if rec else None,
                    last_articles_found=rec.articles_found if rec else 0,
                    last_new_articles=rec.new_articles if rec else 0,
                    last_latency_ms=rec.latency_ms if rec else 0,
                    last_error=rec.error_message if (rec and is_admin) else None,
                )
            )
        api_key, _, _ = controller.resolve_llm_settings()
        return EditorialsMetaResponse(
            refreshing=controller.state.refreshing,
            last_run_at=controller.state.last_run_at,
            last_error=controller.state.last_error if is_admin else None,
            grading=controller.state.grading,
            llm_grading_available=(
                (bool(api_key) or controller._grade_fn is not None) if is_admin else False
            ),
            llm_graded_count=llm_graded_count,
            total_articles_count=total_articles_count,
            last_grade_error=controller.state.last_grade_error if is_admin else None,
            themes=themes,
            sources=sources,
        )

    @router.get("/editorials", response_model=EditorialListResponse)
    def list_editorials(
        user: OptionalUser,
        scope: EditorialScope | None = None,
        source_id: str | None = None,
        theme: str | None = None,
        bookmarked: bool | None = None,
        unread: bool | None = None,
        priority: PriorityTier | None = None,
        author_type: AuthorType | None = None,
        analytical_mode: AnalyticalMode | None = None,
        bcs_paper: BcsPaperFit | None = None,
        min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
        sort: EditorialSort = "score",
        q: str | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> EditorialListResponse:
        total, articles = store.list_articles(
            user_id=user.user_id if user is not None else None,
            scope=scope,
            source_id=source_id,
            theme=theme,
            bookmarked=bookmarked,
            unread=unread,
            priority=priority,
            author_type=author_type,
            analytical_mode=analytical_mode,
            bcs_paper=bcs_paper,
            min_score=min_score,
            sort=sort,
            q=q,
            limit=limit,
            offset=offset,
        )
        return EditorialListResponse(total=total, articles=articles)

    @router.post("/editorials/refresh", status_code=202)
    async def refresh_editorials(
        response: Response,
        _admin: AdminUser,
    ) -> dict[str, bool]:
        if (
            controller.lock.locked()
            or controller.state.refreshing
            or controller.state.grading
        ):
            raise HTTPException(
                status_code=409,
                detail="Editorial refresh or grading already in progress",
            )
        controller.state.refreshing = True
        controller.spawn_refresh()
        response.status_code = 202
        return {"started": True}

    @router.post("/editorials/grade", status_code=202)
    async def grade_editorials_endpoint(
        response: Response,
        _admin: AdminUser,
        payload: Annotated[GradeEditorialsRequest | None, Body()] = None,
    ) -> dict[str, bool]:
        if (
            controller.lock.locked()
            or controller.state.refreshing
            or controller.state.grading
        ):
            raise HTTPException(
                status_code=409,
                detail="Editorial refresh or grading already in progress",
            )
        api_key, _, _ = controller.resolve_llm_settings()
        if not api_key and controller._grade_fn is None:
            raise HTTPException(
                status_code=400,
                detail="GEMINI_API_KEY is not configured for AI editorial grading",
            )
        req = payload or GradeEditorialsRequest()
        controller.state.grading = True
        controller.spawn_grade(
            force_regrade=req.force_regrade,
            max_articles=req.max_articles,
        )
        response.status_code = 202
        return {"started": True}

    @router.post("/editorials/manual", status_code=201, response_model=EditorialArticleDetail)
    def create_manual_editorial(
        payload: ManualEditorialRequest,
        user: MemberUser,
    ) -> EditorialArticleDetail:
        owner_user_id = _resolve_editorial_owner(user, payload.visibility)
        cfg = controller.load_cfg()
        now_utc = datetime.now(UTC)

        title = normalize_paragraph(payload.title)
        if not title:
            raise HTTPException(status_code=422, detail="Title cannot be empty")
        source_name = normalize_paragraph(payload.source_name)
        if not source_name:
            raise HTTPException(status_code=422, detail="source_name cannot be empty")

        paragraphs = split_into_paragraphs(payload.body_text)
        if not paragraphs:
            raise HTTPException(status_code=422, detail="body_text produced no usable paragraphs")

        canon_url: str | None = None
        if payload.url and payload.url.strip():
            try:
                canon_url = canonicalize_url(payload.url)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        author = normalize_paragraph(payload.author) or None
        published_at = (
            parse_published_at(payload.published_at, now_utc)
            if payload.published_at
            else now_utc
        )
        plain_paragraphs = [strip_markdown_block(p) for p in paragraphs]
        plain_body = strip_markdown_paragraphs(paragraphs)
        language = payload.language or detect_editorial_language(f"{title} {plain_body}")
        word_count = sum(len(p.split()) for p in plain_paragraphs)
        reading_time_min = max(1, round(word_count / 220))
        summary = normalize_paragraph(
            truncate_snippet(" ".join(plain_paragraphs[:2]), max_chars=260)
        )
        themes = (
            list(payload.themes)
            if payload.themes is not None
            else tag_editorial(title, plain_body, cfg.themes)
        )

        try:
            detail = store.insert_manual_article(
                source_name=source_name,
                scope=payload.scope,
                language=language,
                title=title,
                author=author,
                url=canon_url,
                published_at=published_at,
                fetched_at=now_utc,
                word_count=word_count,
                reading_time_min=reading_time_min,
                summary=summary,
                paragraphs=paragraphs,
                themes=themes,
                owner_user_id=owner_user_id,
            )
            controller.invalidate_meta_cache()
            return detail
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/editorials/import-url")
    async def import_editorial_url(
        payload: ImportUrlRequest,
        response: Response,
        user: MemberUser,
    ) -> EditorialArticleDetail | ImportUrlPreviewResponse:
        owner_user_id = _resolve_editorial_owner(user, payload.visibility)
        cfg = controller.load_cfg()
        now_utc = datetime.now(UTC)

        try:
            preview = await fetch_and_extract_url(
                payload.url,
                cfg,
                scope=payload.scope,
                source_name=payload.source_name,
                themes=payload.themes,
                now_utc=now_utc,
            )
        except (ValueError, EmptyExtractionError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except UpstreamFetchError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        if not payload.save:
            response.status_code = 200
            return preview

        article_id = (
            article_id_for_url(preview.url)
            if owner_user_id is None
            else f"personal_{uuid4().hex[:16]}"
        )
        saved_id, _ = await asyncio.to_thread(
            store.insert_scraped_article,
            article_id=article_id,
            source_id="url_import",
            source_name=preview.source_name,
            scope=preview.scope,
            language=preview.language,
            url=preview.url,
            title=preview.title,
            author=preview.author,
            published_at=preview.published_at,
            fetched_at=now_utc,
            word_count=preview.word_count,
            reading_time_min=preview.reading_time_min,
            summary=preview.summary,
            paragraphs=preview.paragraphs,
            themes=preview.themes,
            is_manual=False,
            owner_user_id=owner_user_id,
        )
        detail = await asyncio.to_thread(store.get_article, saved_id, user_id=user.user_id)
        if detail is None:
            raise HTTPException(status_code=500, detail="Failed to load imported editorial")
        controller.invalidate_meta_cache()
        response.status_code = 201
        return detail

    @router.get("/editorials/{article_id}", response_model=EditorialArticleDetail)
    def get_editorial(article_id: str, user: OptionalUser) -> EditorialArticleDetail:
        detail = store.get_article(
            article_id,
            user_id=user.user_id if user is not None else None,
        )
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Editorial {article_id!r} not found")
        return detail

    @router.patch("/editorials/{article_id}", response_model=EditorialArticleDetail)
    def patch_editorial(
        article_id: str,
        payload: PatchEditorialRequest,
        user: MemberUser,
    ) -> EditorialArticleDetail:
        exists, owner_user_id = store.get_article_owner(article_id)
        if not exists or (owner_user_id is not None and owner_user_id != user.user_id):
            raise HTTPException(status_code=404, detail=f"Editorial {article_id!r} not found")

        edits_content = (
            payload.title is not None
            or payload.body_markdown is not None
            or payload.themes is not None
        )
        if edits_content:
            if owner_user_id is None and user.role != "admin":
                raise HTTPException(
                    status_code=403,
                    detail="Only Admins can edit Shared Editorials",
                )
            if owner_user_id is not None and owner_user_id != user.user_id:
                raise HTTPException(
                    status_code=403,
                    detail="You can only edit your own Personal Editorials",
                )

        next_title: str | None = None
        if payload.title is not None:
            next_title = normalize_paragraph(payload.title)
            if not next_title:
                raise HTTPException(status_code=422, detail="Title cannot be empty")

        next_paragraphs: list[str] | None = None
        next_word_count: int | None = None
        next_reading_time: int | None = None
        next_summary: str | None = None
        next_language: Language | None = None
        if payload.body_markdown is not None:
            next_paragraphs = split_into_paragraphs(payload.body_markdown)
            if not next_paragraphs:
                raise HTTPException(
                    status_code=422,
                    detail="body_markdown produced no usable paragraphs",
                )
            plain_paragraphs = [strip_markdown_block(p) for p in next_paragraphs]
            next_word_count = sum(len(p.split()) for p in plain_paragraphs)
            next_reading_time = max(1, round(next_word_count / 220))
            next_summary = normalize_paragraph(
                truncate_snippet(" ".join(plain_paragraphs[:2]), max_chars=260)
            )
            title_for_lang = next_title or ""
            next_language = detect_editorial_language(
                f"{title_for_lang} {' '.join(plain_paragraphs)}"
            )

        detail = store.update_article(
            article_id,
            user_id=user.user_id,
            is_read=payload.is_read,
            is_bookmarked=payload.is_bookmarked,
            themes=payload.themes,
            title=next_title,
            paragraphs=next_paragraphs,
            word_count=next_word_count,
            reading_time_min=next_reading_time,
            summary=next_summary,
            language=next_language,
        )
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Editorial {article_id!r} not found")
        return detail

    @router.delete("/editorials/{article_id}", status_code=204)
    def delete_editorial(article_id: str, user: MemberUser) -> Response:
        exists, owner_user_id = store.get_article_owner(article_id)
        if not exists or (owner_user_id is not None and owner_user_id != user.user_id):
            raise HTTPException(status_code=404, detail=f"Editorial {article_id!r} not found")
        if owner_user_id is None and user.role != "admin":
            raise HTTPException(
                status_code=403,
                detail="Only Admins can delete Shared Editorials",
            )
        deleted = store.delete_article(article_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Editorial {article_id!r} not found")
        controller.invalidate_meta_cache()
        return Response(status_code=204)

    @router.get("/annotations", response_model=AnnotationListResponse)
    def list_annotations(
        user: MemberUser,
        article_id: str | None = None,
        theme: str | None = None,
        note_type: NoteType | None = None,
        q: str | None = None,
    ) -> AnnotationListResponse:
        items = store.list_annotations(
            user_id=user.user_id,
            article_id=article_id,
            theme=theme,
            note_type=note_type,
            q=q,
        )
        return AnnotationListResponse(total=len(items), annotations=items)

    @router.get("/annotations/export.md")
    def export_annotations_markdown(
        user: MemberUser,
        theme: str | None = None,
        note_type: NoteType | None = None,
        q: str | None = None,
    ) -> Response:
        cfg = controller.load_cfg()
        items = store.list_annotations(
            user_id=user.user_id, theme=theme, note_type=note_type, q=q
        )
        md = render_notebook_markdown(items, cfg.themes_by_id)
        return Response(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="bcs-essay-notebook.md"'
            },
        )

    @router.post("/annotations", status_code=201, response_model=EditorialAnnotation)
    def create_annotation(
        payload: CreateAnnotationRequest,
        user: MemberUser,
    ) -> EditorialAnnotation:
        try:
            return store.create_annotation(payload, user_id=user.user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.patch("/annotations/{annotation_id}", response_model=EditorialAnnotation)
    def patch_annotation(
        annotation_id: str,
        payload: PatchAnnotationRequest,
        user: MemberUser,
    ) -> EditorialAnnotation:
        updated = store.update_annotation(annotation_id, payload, user_id=user.user_id)
        if updated is None:
            raise HTTPException(
                status_code=404, detail=f"Annotation {annotation_id!r} not found"
            )
        return updated

    @router.delete("/annotations/{annotation_id}", status_code=204)
    def delete_annotation(
        annotation_id: str,
        user: MemberUser,
    ) -> Response:
        deleted = store.delete_annotation(annotation_id, user_id=user.user_id)
        if not deleted:
            raise HTTPException(
                status_code=404, detail=f"Annotation {annotation_id!r} not found"
            )
        return Response(status_code=204)

    return router
