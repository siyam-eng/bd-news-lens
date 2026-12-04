"""ASGI entrypoint factory for production deployments (Heroku, Uvicorn, Gunicorn)."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI

from bdnews.db import load_project_env, resolve_database_urls
from bdnews.server import create_app

_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    lowered = raw.strip().lower()
    if lowered in _TRUE_VALUES:
        return True
    if lowered in _FALSE_VALUES:
        return False
    return default


def _parse_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def create_app_from_env() -> FastAPI:
    """Build the FastAPI application from environment variables for ASGI servers."""
    load_project_env()

    on_heroku = bool(os.getenv("DYNO"))

    config_path = Path(os.getenv("BDNEWS_CONFIG_PATH", "config/sources.yaml"))
    editorials_cfg_env = os.getenv("BDNEWS_EDITORIALS_CONFIG_PATH", "").strip()
    editorials_config_path = Path(editorials_cfg_env) if editorials_cfg_env else None

    db_path = Path(os.getenv("BDNEWS_DB_PATH", "data/news.db"))
    editorials_db_env = os.getenv("BDNEWS_EDITORIALS_DB_PATH", "").strip()
    editorials_db_path = Path(editorials_db_env) if editorials_db_env else None

    export_dir = Path(os.getenv("BDNEWS_EXPORT_DIR", "data/export"))
    static_dir = Path(os.getenv("BDNEWS_STATIC_DIR", "web/dist"))

    auto_refresh_minutes = _parse_int_env(
        "BDNEWS_AUTO_REFRESH_MINUTES", 180 if on_heroku else 0
    )
    refresh_if_missing = _parse_bool_env("BDNEWS_REFRESH_ON_STARTUP", on_heroku)
    use_sqlite = _parse_bool_env("BDNEWS_USE_SQLITE", False)

    database_url, unpooled_url = (None, None) if use_sqlite else resolve_database_urls()

    return create_app(
        config_path=config_path,
        db_path=db_path,
        export_dir=export_dir,
        static_dir=static_dir,
        auto_refresh_minutes=auto_refresh_minutes if auto_refresh_minutes > 0 else None,
        editorials_config_path=editorials_config_path,
        editorials_db_path=editorials_db_path,
        database_url=database_url,
        unpooled_url=unpooled_url,
        refresh_if_missing=refresh_if_missing,
    )
