"""Local FastAPI server serving static bundle + /api/status + single-flight /api/refresh."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import threading
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import Body, FastAPI, HTTPException, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from bdnews.auth import (
    AdminUser,
    AuthConfig,
    AuthService,
    OptionalUser,
    TokenClaims,
    create_auth_router,
    resolve_auth_config,
)
from bdnews.config import load_config
from bdnews.editorials.router import EditorialsController, create_editorials_router
from bdnews.models import PipelineStage
from bdnews.pipeline.genai_client import CompositeCooldownStore, LazySqliteCooldownStore
from bdnews.pipeline.runner import run_pipeline_async

DHAKA_TZ = ZoneInfo("Asia/Dhaka")


class RefreshRequest(BaseModel):
    """Optional parameters passed to POST /api/refresh."""

    no_llm: bool = False


class StatusResponse(BaseModel):
    """Response model for GET /api/status used by frontend dual-mode detection."""

    mode: str = "local"
    refreshing: bool
    stage: PipelineStage
    stage_detail: str | None = None
    last_run_at: str | None = None
    last_error: str | None = None
    llm_enabled: bool
    database_backend: str = "sqlite"
    database_ok: bool = True


@dataclass
class _ServerState:
    refreshing: bool = False
    stage: PipelineStage = "idle"
    stage_detail: str | None = None
    last_run_at: str | None = None
    last_error: str | None = None


def _read_existing_last_run(export_dir: Path) -> str | None:
    digest_path = export_dir / "digest.json"
    if not digest_path.is_file():
        return None
    try:
        data = json.loads(digest_path.read_text(encoding="utf-8"))
        raw = data.get("generated_at")
        if raw:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            return dt.astimezone(DHAKA_TZ).isoformat()
    except (OSError, ValueError):
        return None
    return None


def create_app(
    config_path: Path,
    db_path: Path,
    export_dir: Path,
    static_dir: Path,
    auto_refresh_minutes: int | None = None,
    run_fn: Callable[..., Any] | None = None,
    editorials_config_path: Path | None = None,
    editorials_db_path: Path | None = None,
    editorials_fetch_fn: Callable[..., Any] | None = None,
    editorials_grade_fn: Callable[..., Any] | None = None,
    database_url: str | None = None,
    unpooled_url: str | None = None,
    refresh_if_missing: bool = False,
    auth_config: AuthConfig | None = None,
    token_verifier: Callable[[str], TokenClaims] | None = None,
) -> FastAPI:
    """Create the local FastAPI application for BD News Lens."""
    export_dir.mkdir(parents=True, exist_ok=True)
    static_dir.mkdir(parents=True, exist_ok=True)

    resolved_editorials_cfg: Path | None
    if editorials_config_path is not None:
        resolved_editorials_cfg = editorials_config_path
    else:
        sibling = config_path.parent / "editorials.yaml"
        resolved_editorials_cfg = sibling if sibling.is_file() else None

    resolved_editorials_db = (
        editorials_db_path
        if editorials_db_path is not None
        else db_path.parent / "editorials.db"
    )
    editorials_controller = EditorialsController(
        config_path=resolved_editorials_cfg,
        db_path=resolved_editorials_db,
        llm_config_path=config_path,
        fetch_fn=editorials_fetch_fn,
        grade_fn=editorials_grade_fn,
        database_url=database_url,
        unpooled_url=unpooled_url,
    )
    if (
        editorials_controller.store.backend == "sqlite"
        and db_path != resolved_editorials_db
    ):
        editorials_controller.cooldown_store = CompositeCooldownStore(
            [
                editorials_controller.store,
                LazySqliteCooldownStore(db_path, create_on_write=True),
            ]
        )

    effective_auth_config = auth_config or resolve_auth_config(
        db_backend=editorials_controller.store.backend
    )
    auth_service = AuthService(
        config=effective_auth_config,
        store=editorials_controller.store,
        verifier=token_verifier,
    )

    lock = asyncio.Lock()
    state = _ServerState(last_run_at=_read_existing_last_run(export_dir))
    active_runner = run_fn or run_pipeline_async
    background_tasks: set[asyncio.Task[Any]] = set()

    def _on_stage(stage: PipelineStage, detail: str | None) -> None:
        state.stage = stage
        state.stage_detail = detail

    async def _execute_refresh(no_llm: bool) -> None:
        async with lock:
            state.refreshing = True
            state.stage = "ingesting"
            state.stage_detail = "Starting refresh"
            state.last_error = None
            try:
                extra_db_kwargs: dict[str, Any] = {}
                if database_url is not None:
                    extra_db_kwargs["database_url"] = database_url
                    extra_db_kwargs["unpooled_url"] = unpooled_url
                if active_runner is run_pipeline_async:
                    extra_db_kwargs["cooldown_store"] = editorials_controller.cooldown_store
                if inspect.iscoroutinefunction(active_runner):
                    await active_runner(
                        config_path=config_path,
                        db_path=db_path,
                        export_dir=export_dir,
                        no_llm=no_llm,
                        stage_callback=_on_stage,
                        **extra_db_kwargs,
                    )
                else:
                    await asyncio.to_thread(
                        active_runner,
                        config_path=config_path,
                        db_path=db_path,
                        export_dir=export_dir,
                        no_llm=no_llm,
                        stage_callback=_on_stage,
                        **extra_db_kwargs,
                    )
                state.last_run_at = datetime.now(DHAKA_TZ).isoformat(timespec="seconds")
            except Exception as exc:
                state.last_error = str(exc)
            finally:
                state.refreshing = False
                state.stage = "idle"
                state.stage_detail = None

    def _spawn_refresh(no_llm: bool) -> asyncio.Task[Any]:
        task = asyncio.create_task(_execute_refresh(no_llm))
        background_tasks.add(task)
        task.add_done_callback(background_tasks.discard)
        return task

    @asynccontextmanager
    async def lifespan(_app: FastAPI):  # type: ignore[no-untyped-def]
        scheduler_task: asyncio.Task[Any] | None = None
        if auto_refresh_minutes and auto_refresh_minutes > 0:

            async def _auto_loop() -> None:
                while True:
                    await asyncio.sleep(auto_refresh_minutes * 60)
                    if not lock.locked() and not state.refreshing:
                        _spawn_refresh(no_llm=False)

            scheduler_task = asyncio.create_task(_auto_loop())
        if (
            refresh_if_missing
            and not (export_dir / "digest.json").is_file()
            and not lock.locked()
            and not state.refreshing
        ):
            state.refreshing = True
            state.stage = "ingesting"
            state.stage_detail = "Initial startup refresh"
            _spawn_refresh(no_llm=False)
        try:
            yield
        finally:
            if scheduler_task is not None:
                scheduler_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await scheduler_task
            for task in list(background_tasks):
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await editorials_controller.shutdown()

    app = FastAPI(title="BD News Lens Local Server", lifespan=lifespan)
    app.state.auth_service = auth_service
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    ping_lock = threading.Lock()
    last_ping_ok = True
    last_ping_ts = time.monotonic()
    ping_ttl_seconds = 30.0

    def _get_cached_db_ok() -> bool:
        nonlocal last_ping_ok, last_ping_ts
        now = time.monotonic()
        with ping_lock:
            if (now - last_ping_ts) < ping_ttl_seconds:
                return last_ping_ok
        ok = editorials_controller.store.ping()
        with ping_lock:
            last_ping_ok = ok
            last_ping_ts = time.monotonic()
        return ok

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        db_ok = _get_cached_db_ok()
        return {
            "status": "ok" if db_ok else "degraded",
            "database_backend": editorials_controller.store.backend,
            "database_ok": db_ok,
        }

    @app.get("/api/status", response_model=StatusResponse)
    def get_status(user: OptionalUser) -> StatusResponse:
        cfg = load_config(config_path)
        llm_enabled = bool(cfg.llm.api_key) and not cfg.llm.no_llm
        is_admin = user is not None and user.role == "admin"
        return StatusResponse(
            mode="local",
            refreshing=state.refreshing,
            stage=state.stage,
            stage_detail=state.stage_detail if is_admin else None,
            last_run_at=state.last_run_at,
            last_error=state.last_error if is_admin else None,
            llm_enabled=llm_enabled,
            database_backend=editorials_controller.store.backend,
            database_ok=_get_cached_db_ok(),
        )

    @app.post("/api/refresh", status_code=202)
    async def post_refresh(
        response: Response,
        _admin: AdminUser,
        payload: Annotated[RefreshRequest | None, Body()] = None,
    ) -> dict[str, Any]:
        if lock.locked() or state.refreshing:
            raise HTTPException(
                status_code=409,
                detail=f"Refresh already in progress (stage: {state.stage})",
            )
        no_llm = payload.no_llm if payload is not None else False
        state.refreshing = True
        state.stage = "ingesting"
        _spawn_refresh(no_llm=no_llm)
        response.status_code = 202
        return {"started": True, "stage": state.stage}

    app.include_router(create_auth_router(auth_service))
    app.include_router(create_editorials_router(editorials_controller, auth_service=auth_service))
    app.mount("/data", StaticFiles(directory=str(export_dir)), name="data")
    app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
    return app
