"""Shared pytest fixtures for backend test isolation."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear env vars that load_project_env() could populate from .env/.env.local."""
    for key in (
        "NEON_AUTH_BASE_URL",
        "NEON_AUTH_URL",
        "NEON_AUTH_JWKS_URL",
        "BDNEWS_ADMIN_EMAILS",
        "DATABASE_URL",
        "DATABASE_URL_UNPOOLED",
    ):
        monkeypatch.delenv(key, raising=False)
