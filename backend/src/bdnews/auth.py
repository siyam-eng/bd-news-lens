"""Authentication, Neon Auth JWKS verification, and Member/Admin routes."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import urlparse

import httpx
import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response

from bdnews.db import DbBackend
from bdnews.editorials.models import (
    AdminUserSummary,
    AuthConfigResponse,
    AuthMeResponse,
    PatchAdminUserRequest,
    PatchProfileRequest,
    SyncVisitorRequest,
    SyncVisitorResponse,
    UserProfile,
    UserRole,
)
from bdnews.editorials.storage import EditorialStore

LOCAL_ADMIN_ID = "local-admin"
LOCAL_ADMIN_EMAIL = "local@bdnews.local"
LOCAL_ADMIN_NAME = "Local Admin"


@dataclass(frozen=True)
class TokenClaims:
    """Verified identity claims extracted from a Neon Auth JWT."""

    sub: str
    email: str
    name: str = ""


@dataclass(frozen=True)
class AuthConfig:
    """Runtime authentication configuration for FastAPI and /api/auth/config."""

    neon_auth_url: str | None = None
    jwks_url: str | None = None
    admin_emails: frozenset[str] = frozenset()
    local_bypass: bool = False
    allow_test_headers: bool = False


def resolve_auth_config(*, db_backend: DbBackend) -> AuthConfig:
    """Resolve AuthConfig from environment variables.

    ``local_bypass`` is enabled ONLY in SQLite mode when Neon Auth env vars are unset.
    Postgres deployments NEVER enable ``local_bypass``.
    """
    raw_base = (os.getenv("NEON_AUTH_BASE_URL") or os.getenv("NEON_AUTH_URL") or "").strip()
    neon_auth_url = raw_base.rstrip("/") if raw_base else None

    raw_jwks = (os.getenv("NEON_AUTH_JWKS_URL") or "").strip()
    jwks_url: str | None = raw_jwks if raw_jwks else None
    if jwks_url is None and neon_auth_url is not None:
        jwks_url = f"{neon_auth_url}/.well-known/jwks.json"

    raw_admins = os.getenv("BDNEWS_ADMIN_EMAILS", "")
    admin_emails = frozenset(
        part.strip().lower() for part in raw_admins.split(",") if part.strip()
    )

    local_bypass = neon_auth_url is None and jwks_url is None and db_backend == "sqlite"
    return AuthConfig(
        neon_auth_url=neon_auth_url,
        jwks_url=jwks_url,
        admin_emails=admin_emails,
        local_bypass=local_bypass,
        allow_test_headers=False,
    )


class _HttpxPyJWKClient(jwt.PyJWKClient):
    """PyJWKClient subclass that fetches JWKS via httpx instead of urllib."""

    def fetch_data(self) -> Any:
        try:
            response = httpx.get(
                self.uri,
                headers=self.headers,
                timeout=self.timeout,
                follow_redirects=False,
            )
            response.raise_for_status()
            jwk_set = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise jwt.PyJWKClientConnectionError(
                f'Fail to fetch data from the url, err: "{exc}"'
            ) from exc

        jwk_set = self._as_jwk_set_payload(jwk_set)
        if self.jwk_set_cache is not None:
            self.jwk_set_cache.put(jwk_set)
        self._last_successful_fetch = time.monotonic()
        return jwk_set


class NeonJwtVerifier:
    """Verifies Neon Auth (Better Auth) bearer JWTs against cached JWKS."""

    def __init__(self, jwks_url: str, *, issuer_url: str | None = None) -> None:
        self.jwks_url = jwks_url
        self.issuer_url = issuer_url.rstrip("/") if issuer_url else None
        self._jwk_client = _HttpxPyJWKClient(
            jwks_url,
            cache_jwk_set=True,
            lifespan=3600,
        )

    def __call__(self, token: str) -> TokenClaims:
        try:
            signing_key = self._jwk_client.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["EdDSA", "RS256", "ES256"],
                options={"verify_aud": False},
            )
        except jwt.PyJWTError as exc:
            raise HTTPException(status_code=401, detail="Invalid or expired token") from exc

        if self.issuer_url:
            raw_iss = str(payload.get("iss") or "").rstrip("/")
            if not raw_iss:
                raise HTTPException(status_code=401, detail="Token missing issuer")
            expected_parsed = urlparse(self.issuer_url)
            actual_parsed = urlparse(raw_iss)
            same_exact = raw_iss == self.issuer_url
            same_origin = (
                expected_parsed.scheme == actual_parsed.scheme
                and expected_parsed.netloc == actual_parsed.netloc
            )
            if not (same_exact or same_origin):
                raise HTTPException(status_code=401, detail="Invalid token issuer")

        sub = str(payload.get("sub") or "").strip()
        email = str(payload.get("email") or "").strip().lower()
        name = str(payload.get("name") or "").strip()
        if not sub or not email:
            raise HTTPException(status_code=401, detail="Token missing subject or email")
        return TokenClaims(sub=sub, email=email, name=name)


def _parse_test_user_header(raw: str) -> tuple[UserRole, str, str, str] | None:
    """Parse ``X-BDNews-Test-User`` header for offline tests.

    Supported formats:
    - ``visitor`` / ``none`` -> returns None (unauthenticated Visitor)
    - ``member:<user_id>:<email>[:<display_name>]``
    - ``admin:<user_id>:<email>[:<display_name>]``
    """
    value = raw.strip()
    if not value or value.lower() in {"visitor", "none"}:
        return None
    parts = value.split(":", 3)
    if len(parts) < 3 or parts[0] not in {"member", "admin"}:
        raise HTTPException(status_code=400, detail="Invalid test user header")
    role: UserRole = "admin" if parts[0] == "admin" else "member"
    user_id = parts[1].strip()
    email = parts[2].strip().lower()
    display_name = parts[3].strip() if len(parts) > 3 and parts[3].strip() else email.split("@")[0]
    if not user_id or not email:
        raise HTTPException(status_code=400, detail="Invalid test user header")
    return (role, user_id, email, display_name)


class AuthService:
    """Resolves Visitor / Member / Admin identity and caches legacy-claim completion."""

    def __init__(
        self,
        *,
        config: AuthConfig,
        store: EditorialStore,
        verifier: Callable[[str], TokenClaims] | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.verifier: Callable[[str], TokenClaims] | None = verifier
        if self.verifier is None and config.jwks_url:
            self.verifier = NeonJwtVerifier(config.jwks_url, issuer_url=config.neon_auth_url)
        self._legacy_lock = threading.Lock()
        self._legacy_claimed_empty = False

    def _maybe_claim_legacy(self, admin_user_id: str) -> None:
        if self._legacy_claimed_empty:
            return
        with self._legacy_lock:
            if self._legacy_claimed_empty:
                return
            if self.store.has_unclaimed_legacy_data():
                self.store.claim_legacy_data(admin_user_id)
            self._legacy_claimed_empty = True

    def resolve_request_user(
        self,
        authorization: str | None = None,
        test_user_header: str | None = None,
    ) -> UserProfile | None:
        """Resolve the current request's Member/Admin profile, or None for a Visitor."""
        if test_user_header is not None and (
            self.config.local_bypass or self.config.allow_test_headers
        ):
            parsed = _parse_test_user_header(test_user_header)
            if parsed is None:
                return None
            role, user_id, email, display_name = parsed
            profile, _ = self.store.ensure_user_profile(
                user_id=user_id,
                email=email,
                display_name=display_name,
                default_role=role,
            )
            if not profile.is_active:
                raise HTTPException(status_code=403, detail="Account is deactivated")
            if profile.role == "admin":
                self._maybe_claim_legacy(profile.user_id)
            return profile

        if authorization:
            scheme, _, token = authorization.strip().partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                raise HTTPException(status_code=401, detail="Invalid authorization header")
            if self.verifier is None:
                raise HTTPException(status_code=401, detail="Bearer authentication not configured")
            claims = self.verifier(token.strip())
            default_role: UserRole = (
                "admin" if claims.email in self.config.admin_emails else "member"
            )
            profile, _ = self.store.ensure_user_profile(
                user_id=claims.sub,
                email=claims.email,
                display_name=claims.name or claims.email.split("@", 1)[0],
                default_role=default_role,
            )
            if not profile.is_active:
                raise HTTPException(status_code=403, detail="Account is deactivated")
            if profile.role == "admin":
                self._maybe_claim_legacy(profile.user_id)
            return profile

        if self.config.local_bypass:
            profile, _ = self.store.ensure_user_profile(
                user_id=LOCAL_ADMIN_ID,
                email=LOCAL_ADMIN_EMAIL,
                display_name=LOCAL_ADMIN_NAME,
                default_role="admin",
            )
            if not profile.is_active:
                raise HTTPException(status_code=403, detail="Account is deactivated")
            self._maybe_claim_legacy(profile.user_id)
            return profile

        return None

    def get_optional_user(
        self,
        authorization: Annotated[str | None, Header()] = None,
        x_bdnews_test_user: Annotated[str | None, Header()] = None,
    ) -> UserProfile | None:
        return self.resolve_request_user(authorization, x_bdnews_test_user)

    def require_member(
        self,
        authorization: Annotated[str | None, Header()] = None,
        x_bdnews_test_user: Annotated[str | None, Header()] = None,
    ) -> UserProfile:
        user = self.resolve_request_user(authorization, x_bdnews_test_user)
        if user is None:
            raise HTTPException(status_code=401, detail="Sign in required")
        return user

    def require_admin(
        self,
        authorization: Annotated[str | None, Header()] = None,
        x_bdnews_test_user: Annotated[str | None, Header()] = None,
    ) -> UserProfile:
        user = self.require_member(authorization, x_bdnews_test_user)
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Admin access required")
        return user


def get_optional_user(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    x_bdnews_test_user: Annotated[str | None, Header()] = None,
) -> UserProfile | None:
    """FastAPI dependency returning the signed-in UserProfile or None for Visitors."""
    auth_service: AuthService | None = getattr(request.app.state, "auth_service", None)
    if auth_service is None:
        return None
    return auth_service.resolve_request_user(authorization, x_bdnews_test_user)


def require_member(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    x_bdnews_test_user: Annotated[str | None, Header()] = None,
) -> UserProfile:
    """FastAPI dependency requiring an active Member or Admin session."""
    auth_service: AuthService | None = getattr(request.app.state, "auth_service", None)
    if auth_service is None:
        raise HTTPException(status_code=500, detail="Auth service not initialized")
    user = auth_service.resolve_request_user(authorization, x_bdnews_test_user)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    return user


def require_admin(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    x_bdnews_test_user: Annotated[str | None, Header()] = None,
) -> UserProfile:
    """FastAPI dependency requiring an active Admin session."""
    user = require_member(request, authorization, x_bdnews_test_user)
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


OptionalUser = Annotated[UserProfile | None, Depends(get_optional_user)]
MemberUser = Annotated[UserProfile, Depends(require_member)]
AdminUser = Annotated[UserProfile, Depends(require_admin)]


def create_auth_router(auth_service: AuthService) -> APIRouter:
    """Create FastAPI routes for auth discovery, profile, visitor sync, and admin users."""
    router = APIRouter(prefix="/api", tags=["auth"])
    store = auth_service.store

    @router.get("/auth/config", response_model=AuthConfigResponse)
    def get_auth_config() -> AuthConfigResponse:
        return AuthConfigResponse(
            auth_mode="local_bypass" if auth_service.config.local_bypass else "neon",
            neon_auth_url=auth_service.config.neon_auth_url,
        )

    @router.get("/auth/me", response_model=AuthMeResponse)
    def get_auth_me(user: OptionalUser) -> AuthMeResponse:
        return AuthMeResponse(authenticated=user is not None, user=user)

    @router.patch("/auth/profile", response_model=UserProfile)
    def patch_auth_profile(
        payload: PatchProfileRequest,
        user: MemberUser,
    ) -> UserProfile:
        fields_set = payload.model_fields_set
        next_name: str | None = None
        next_bio: str | None = None
        next_focus: str | None = None

        if "display_name" in fields_set:
            if payload.display_name is None or not payload.display_name.strip():
                raise HTTPException(status_code=422, detail="Display name cannot be empty")
            next_name = " ".join(payload.display_name.split())
            if len(next_name) > 80:
                raise HTTPException(status_code=422, detail="Display name must be <= 80 chars")
        if "bio" in fields_set:
            next_bio = (payload.bio or "").strip()
            if len(next_bio) > 280:
                raise HTTPException(status_code=422, detail="Bio must be <= 280 chars")
        if "study_focus" in fields_set:
            next_focus = (payload.study_focus or "").strip()
            if len(next_focus) > 100:
                raise HTTPException(status_code=422, detail="Study focus must be <= 100 chars")

        updated = store.update_user_profile(
            user.user_id,
            display_name=next_name,
            bio=next_bio,
            study_focus=next_focus,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="User profile not found")
        return updated

    @router.post("/auth/sync-visitor", response_model=SyncVisitorResponse)
    def sync_visitor(
        payload: SyncVisitorRequest,
        user: MemberUser,
    ) -> SyncVisitorResponse:
        return store.sync_visitor_data(
            user_id=user.user_id,
            study_states=payload.study_states,
            annotations=payload.annotations,
        )

    @router.delete("/auth/account", status_code=204)
    def delete_own_account(user: MemberUser) -> Response:
        if user.role == "admin" and store.count_active_admins() <= 1:
            raise HTTPException(
                status_code=400,
                detail="Cannot delete the last active Admin account",
            )
        deleted = store.delete_user_cascade(user.user_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="User profile not found")
        return Response(status_code=204)

    @router.get("/admin/users", response_model=list[AdminUserSummary])
    def list_admin_users(_admin: AdminUser) -> list[AdminUserSummary]:
        return store.list_users_with_stats()

    @router.patch("/admin/users/{target_user_id}", response_model=UserProfile)
    def patch_admin_user(
        target_user_id: str,
        payload: PatchAdminUserRequest,
        _admin: AdminUser,
    ) -> UserProfile:
        target = store.get_user_profile(target_user_id)
        if target is None:
            raise HTTPException(status_code=404, detail=f"User {target_user_id!r} not found")

        next_role = payload.role if payload.role is not None else target.role
        next_active = payload.is_active if payload.is_active is not None else target.is_active
        was_active_admin = target.role == "admin" and target.is_active
        will_be_active_admin = next_role == "admin" and next_active
        if was_active_admin and not will_be_active_admin and store.count_active_admins() <= 1:
            raise HTTPException(
                status_code=400,
                detail="Cannot demote or deactivate the last active Admin",
            )

        updated = store.update_user_admin_fields(
            target_user_id,
            role=payload.role,
            is_active=payload.is_active,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail=f"User {target_user_id!r} not found")
        return updated

    @router.delete("/admin/users/{target_user_id}", status_code=204)
    def delete_admin_user(
        target_user_id: str,
        admin: AdminUser,
    ) -> Response:
        if target_user_id == admin.user_id:
            raise HTTPException(
                status_code=400,
                detail="Use Profile settings to delete your own account",
            )
        target = store.get_user_profile(target_user_id)
        if target is None:
            raise HTTPException(status_code=404, detail=f"User {target_user_id!r} not found")
        if target.role == "admin" and target.is_active and store.count_active_admins() <= 1:
            raise HTTPException(
                status_code=400,
                detail="Cannot delete the last active Admin account",
            )
        store.delete_user_cascade(target_user_id)
        return Response(status_code=204)

    return router
