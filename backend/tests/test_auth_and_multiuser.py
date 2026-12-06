"""Comprehensive tests for multi-user auth, JWKS verification, scoping, and migrations."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from bdnews.auth import AuthConfig, NeonJwtVerifier, resolve_auth_config
from bdnews.editorials.storage import EditorialStore
from bdnews.server import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
EDITORIALS_YAML = REPO_ROOT / "config" / "editorials.yaml"


def _write_min_sources(path: Path) -> None:
    path.write_text(
        """
perspectives:
  mainstream:
    label_en: Mainstream
    label_bn: মূলধারা
    color: "#2563eb"
sources:
  - id: test_src
    name: Test Source
    name_bn: টেস্ট সোর্স
    language: en
    category: english_daily
    perspective: mainstream
    enabled: false
    homepage_url: https://example.com
llm:
  primary_model: gemini-4-neon
  fallback_model: gemini-4-hydrogen
  no_llm: true
""".strip(),
        encoding="utf-8",
    )


def _make_app(
    tmp_path: Path,
    *,
    auth_config: AuthConfig | None = None,
    seed_shared: bool = True,
):
    cfg_path = tmp_path / "sources.yaml"
    _write_min_sources(cfg_path)
    static_dir = tmp_path / "static"
    static_dir.mkdir(exist_ok=True)
    (static_dir / "index.html").write_text("<h1>OK</h1>", encoding="utf-8")
    ed_db = tmp_path / "editorials.db"

    if seed_shared:
        now = datetime(2026, 12, 5, 6, 0, tzinfo=UTC)
        with EditorialStore(ed_db) as store:
            store.insert_scraped_article(
                article_id="shared_1",
                source_id="daily_star_editorial",
                source_name="The Daily Star",
                scope="bangladesh",
                language="en",
                url="https://www.thedailystar.net/opinion/editorial/news/shared-1",
                title="Shared Editorial One",
                author="Editorial Board",
                published_at=now,
                fetched_at=now,
                word_count=200,
                reading_time_min=1,
                summary="Summary of shared editorial one.",
                paragraphs=[
                    "Bangladesh export diversification requires structural reform.",
                    "Inflation reached 9.8 percent in urban centers.",
                ],
                themes=["economy_ldc"],
            )

    cfg = auth_config or AuthConfig(
        neon_auth_url="https://auth.example.test/neondb/auth",
        jwks_url="https://auth.example.test/neondb/auth/.well-known/jwks.json",
        admin_emails=frozenset({"admin@example.com"}),
        local_bypass=False,
        allow_test_headers=True,
    )
    return create_app(
        config_path=cfg_path,
        db_path=tmp_path / "news.db",
        export_dir=tmp_path / "export",
        static_dir=static_dir,
        editorials_config_path=EDITORIALS_YAML,
        editorials_db_path=ed_db,
        auth_config=cfg,
    )


def test_resolve_auth_config_never_bypasses_on_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEON_AUTH_BASE_URL", raising=False)
    monkeypatch.delenv("NEON_AUTH_URL", raising=False)
    monkeypatch.delenv("NEON_AUTH_JWKS_URL", raising=False)
    monkeypatch.setenv("BDNEWS_ADMIN_EMAILS", "Admin@Example.com, second@example.com ")

    sqlite_cfg = resolve_auth_config(db_backend="sqlite")
    assert sqlite_cfg.local_bypass is True
    assert sqlite_cfg.admin_emails == frozenset({"admin@example.com", "second@example.com"})

    pg_cfg = resolve_auth_config(db_backend="postgres")
    assert pg_cfg.local_bypass is False
    assert pg_cfg.neon_auth_url is None


def test_role_gating_and_status_meta_sanitization(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    admin_hdr = {"X-BDNews-Test-User": "admin:adm1:admin@example.com:Admin User"}
    member_hdr = {"X-BDNews-Test-User": "member:mem1:member@example.com:Member One"}

    with TestClient(app) as client:
        # Visitor cannot trigger operational mutations
        assert client.post("/api/refresh").status_code == 401
        assert client.post("/api/editorials/refresh").status_code == 401
        assert client.post("/api/editorials/grade").status_code == 401
        assert client.get("/api/admin/users").status_code == 401

        # Member gets 403 on admin-only endpoints and cannot edit/delete Shared Editorial
        assert client.post("/api/refresh", headers=member_hdr).status_code == 403
        assert client.post("/api/editorials/refresh", headers=member_hdr).status_code == 403
        assert client.post("/api/editorials/grade", headers=member_hdr).status_code == 403
        assert client.get("/api/admin/users", headers=member_hdr).status_code == 403
        assert (
            client.patch(
                "/api/editorials/shared_1",
                json={"title": "Hacked"},
                headers=member_hdr,
            ).status_code
            == 403
        )
        assert client.delete("/api/editorials/shared_1", headers=member_hdr).status_code == 403

        # Visitor & Member get sanitized /api/status and /api/editorials/meta
        visitor_meta = client.get("/api/editorials/meta").json()
        member_meta = client.get("/api/editorials/meta", headers=member_hdr).json()
        assert visitor_meta["llm_grading_available"] is False
        assert member_meta["llm_grading_available"] is False
        assert all(src["last_status"] is None for src in visitor_meta["sources"])
        assert all(src["last_error"] is None for src in member_meta["sources"])

        # Admin can edit Shared Editorial
        patched = client.patch(
            "/api/editorials/shared_1",
            json={"title": "Admin Updated Shared Title"},
            headers=admin_hdr,
        )
        assert patched.status_code == 200
        assert patched.json()["title"] == "Admin Updated Shared Title"


@respx.mock
def test_personal_editorials_isolation_url_scoping_and_no_llm_quota(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    mem_a = {"X-BDNews-Test-User": "member:u_a:a@example.com:Reader A"}
    mem_b = {"X-BDNews-Test-User": "member:u_b:b@example.com:Reader B"}
    adm = {"X-BDNews-Test-User": "admin:u_adm:admin@example.com:Admin"}

    shared_url = "https://www.thedailystar.net/opinion/editorial/news/shared-1"
    respx.get(shared_url).mock(
        return_value=httpx.Response(
            200,
            text="""
            <html><head><title>Shared URL Copy</title></head>
            <body><article>
              <h1>Shared URL Copy</h1>
              <p>First extracted paragraph with enough text for extraction.</p>
              <p>Second extracted paragraph covering Bangladesh economic policy and governance.</p>
            </article></body></html>
            """,
        )
    )

    with TestClient(app) as client:
        # Member cannot publish Shared Editorial
        forbidden_shared = client.post(
            "/api/editorials/manual",
            json={
                "title": "Public Attempt",
                "source_name": "Custom",
                "scope": "bangladesh",
                "body_text": "Paragraph one with enough words.",
                "visibility": "shared",
            },
            headers=mem_a,
        )
        assert forbidden_shared.status_code == 403

        # Member A creates a Personal Editorial with same URL as Shared Editorial -> allowed!
        import_a = client.post(
            "/api/editorials/import-url",
            json={"url": shared_url, "save": True, "visibility": "personal"},
            headers=mem_a,
        )
        assert import_a.status_code == 201
        pers_a = import_a.json()
        assert pers_a["is_personal"] is True
        assert pers_a["owner_user_id"] == "u_a"

        # Member B imports the SAME URL into their own Personal Editorial -> allowed!
        import_b = client.post(
            "/api/editorials/import-url",
            json={"url": shared_url, "save": True},
            headers=mem_b,
        )
        assert import_b.status_code == 201
        pers_b = import_b.json()
        assert pers_b["id"] != pers_a["id"]
        assert pers_b["owner_user_id"] == "u_b"

        # Duplicate manual URL inside Member A's own scope -> 409
        dup_a = client.post(
            "/api/editorials/manual",
            json={
                "title": "Duplicate Personal URL",
                "source_name": "Daily Star",
                "scope": "bangladesh",
                "url": shared_url,
                "body_text": "Duplicate personal URL test body.",
            },
            headers=mem_a,
        )
        assert dup_a.status_code == 409

        # Member A sees Shared + own Personal (2); Member B sees Shared + own Personal (2);
        # Visitor & Admin see only Shared (1)
        list_a = client.get("/api/editorials", headers=mem_a).json()
        list_b = client.get("/api/editorials", headers=mem_b).json()
        list_vis = client.get("/api/editorials").json()
        list_adm = client.get("/api/editorials", headers=adm).json()
        assert {item["id"] for item in list_a["articles"]} == {"shared_1", pers_a["id"]}
        assert {item["id"] for item in list_b["articles"]} == {"shared_1", pers_b["id"]}
        assert {item["id"] for item in list_vis["articles"]} == {"shared_1"}
        assert {item["id"] for item in list_adm["articles"]} == {"shared_1"}

        # Member B & Admin cannot view, edit, or delete Member A's Personal Editorial
        assert client.get(f"/api/editorials/{pers_a['id']}", headers=mem_b).status_code == 404
        assert client.get(f"/api/editorials/{pers_a['id']}", headers=adm).status_code == 404
        assert (
            client.patch(
                f"/api/editorials/{pers_a['id']}",
                json={"title": "Tamper"},
                headers=adm,
            ).status_code
            == 404
        )
        assert client.delete(f"/api/editorials/{pers_a['id']}", headers=mem_b).status_code == 404

        # Member A CAN edit & delete their own Personal Editorial
        upd_a = client.patch(
            f"/api/editorials/{pers_a['id']}",
            json={"title": "My Edited Personal Piece"},
            headers=mem_a,
        )
        assert upd_a.status_code == 200
        assert upd_a.json()["title"] == "My Edited Personal Piece"

        # Personal Editorials are excluded from LLM grading queue & shared grading stats
        with EditorialStore(tmp_path / "editorials.db") as store:
            llm_queue = store.list_articles_for_llm_grading(limit=50)
            assert [a.id for a in llm_queue] == ["shared_1"]
            llm_cnt, total_shared = store.get_grading_stats()
            assert (llm_cnt, total_shared) == (0, 1)

        assert client.delete(f"/api/editorials/{pers_a['id']}", headers=mem_a).status_code == 204


def test_per_user_study_state_annotations_privacy_and_visitor_sync(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    mem_a = {"X-BDNews-Test-User": "member:u_a:a@example.com:Reader A"}
    mem_b = {"X-BDNews-Test-User": "member:u_b:b@example.com:Reader B"}

    with TestClient(app) as client:
        # Member A marks shared_1 read + bookmarked and adds an annotation
        p_a = client.patch(
            "/api/editorials/shared_1",
            json={"is_read": True, "is_bookmarked": True},
            headers=mem_a,
        )
        assert p_a.status_code == 200
        assert p_a.json()["is_read"] is True
        assert p_a.json()["is_bookmarked"] is True

        ann_a = client.post(
            "/api/annotations",
            json={
                "article_id": "shared_1",
                "paragraph_index": 1,
                "start_offset": 18,
                "end_offset": 29,
                "quote_text": "9.8 percent",
                "note_type": "data_stat",
                "theme_id": "economy_ldc",
                "note_body": "Member A private note",
            },
            headers=mem_a,
        )
        assert ann_a.status_code == 201
        ann_a_id = ann_a.json()["id"]

        # Member B & Visitor see clean unread/unbookmarked/zero-annotations state
        detail_b = client.get("/api/editorials/shared_1", headers=mem_b).json()
        assert detail_b["is_read"] is False
        assert detail_b["is_bookmarked"] is False
        assert detail_b["annotations"] == []
        assert client.get("/api/annotations", headers=mem_b).json()["total"] == 0

        detail_vis = client.get("/api/editorials/shared_1").json()
        assert detail_vis["is_read"] is False
        assert detail_vis["annotations"] == []

        # Member B cannot mutate or delete Member A's annotation
        assert (
            client.patch(
                f"/api/annotations/{ann_a_id}",
                json={"note_body": "Overwrite"},
                headers=mem_b,
            ).status_code
            == 404
        )
        assert client.delete(f"/api/annotations/{ann_a_id}", headers=mem_b).status_code == 404

        # Visitor sync merges study states + annotations, deduping duplicates and skipping invalid
        sync_payload = {
            "study_states": [
                {"article_id": "shared_1", "is_read": False, "is_bookmarked": True},
                {"article_id": "deleted_missing", "is_read": True, "is_bookmarked": False},
            ],
            "annotations": [
                {
                    "article_id": "shared_1",
                    "paragraph_index": 0,
                    "start_offset": 0,
                    "end_offset": 10,
                    "quote_text": "Bangladesh",
                    "note_type": "note",
                    "note_body": "Local visitor note",
                },
                {
                    "article_id": "shared_1",
                    "paragraph_index": 0,
                    "start_offset": 0,
                    "end_offset": 10,
                    "quote_text": "Bangladesh",
                    "note_type": "note",
                    "note_body": "Duplicate skipped",
                },
                {
                    "article_id": "missing_art",
                    "paragraph_index": 0,
                    "start_offset": 0,
                    "end_offset": 4,
                    "quote_text": "Test",
                    "note_type": "note",
                },
            ],
        }
        sync_resp = client.post("/api/auth/sync-visitor", json=sync_payload, headers=mem_b)
        assert sync_resp.status_code == 200
        assert sync_resp.json() == {
            "synced_study_states": 1,
            "synced_annotations": 1,
            "skipped_annotations": 2,
        }
        detail_b_after = client.get("/api/editorials/shared_1", headers=mem_b).json()
        assert detail_b_after["is_bookmarked"] is True
        assert detail_b_after["is_read"] is False
        assert len(detail_b_after["annotations"]) == 1
        assert detail_b_after["annotations"][0]["note_body"] == "Local visitor note"


def test_legacy_sqlite_migration_and_first_admin_claim(tmp_path: Path) -> None:
    ed_db = tmp_path / "editorials.db"
    conn = sqlite3.connect(ed_db)
    conn.executescript(
        """
        CREATE TABLE editorial_articles (
            id TEXT PRIMARY KEY, source_id TEXT NOT NULL, source_name TEXT NOT NULL,
            scope TEXT NOT NULL, language TEXT NOT NULL, url TEXT UNIQUE,
            title TEXT NOT NULL, author TEXT, published_at TEXT NOT NULL,
            fetched_at TEXT NOT NULL, word_count INTEGER NOT NULL DEFAULT 0,
            reading_time_min INTEGER NOT NULL DEFAULT 1, summary TEXT NOT NULL DEFAULT '',
            paragraphs_json TEXT NOT NULL, themes_json TEXT NOT NULL DEFAULT '[]',
            is_manual INTEGER NOT NULL DEFAULT 0, is_read INTEGER NOT NULL DEFAULT 0,
            is_bookmarked INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE editorial_annotations (
            id TEXT PRIMARY KEY,
            article_id TEXT NOT NULL REFERENCES editorial_articles(id) ON DELETE CASCADE,
            paragraph_index INTEGER NOT NULL, start_offset INTEGER NOT NULL,
            end_offset INTEGER NOT NULL, quote_text TEXT NOT NULL,
            note_type TEXT NOT NULL, theme_id TEXT, note_body TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        INSERT INTO editorial_articles VALUES (
            'leg_1', 'ds', 'Daily Star', 'bangladesh', 'en', 'https://ex/leg1',
            'Legacy Editorial', NULL, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z',
            50, 1, 'Summary', '["Legacy paragraph text for annotation."]', '["economy_ldc"]',
            0, 1, 1
        );
        INSERT INTO editorial_annotations VALUES (
            'leg_ann_1', 'leg_1', 0, 0, 6, 'Legacy', 'note', 'economy_ldc',
            'My old personal note', '2026-12-01T01:00:00Z', '2026-12-01T01:00:00Z'
        );
        """
    )
    conn.commit()
    conn.close()

    # Boot app with explicit non-bypass auth so first Admin sign-in claims legacy data
    cfg_path = tmp_path / "sources.yaml"
    _write_min_sources(cfg_path)
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<h1>OK</h1>", encoding="utf-8")

    app = create_app(
        config_path=cfg_path,
        db_path=tmp_path / "news.db",
        export_dir=tmp_path / "export",
        static_dir=static_dir,
        editorials_config_path=EDITORIALS_YAML,
        editorials_db_path=ed_db,
        auth_config=AuthConfig(local_bypass=False, allow_test_headers=True),
    )

    mem_hdr = {"X-BDNews-Test-User": "member:u_mem:reader@example.com:Reader"}
    adm_hdr = {"X-BDNews-Test-User": "admin:u_adm:owner@example.com:Owner"}

    with TestClient(app) as client:
        # Regular Member signing in first must NOT get legacy data
        mem_detail = client.get("/api/editorials/leg_1", headers=mem_hdr).json()
        assert mem_detail["is_read"] is False
        assert mem_detail["is_bookmarked"] is False
        assert mem_detail["annotations"] == []

        # First Admin sign-in atomically claims legacy annotations + read/bookmark flags!
        adm_detail = client.get("/api/editorials/leg_1", headers=adm_hdr).json()
        assert adm_detail["is_read"] is True
        assert adm_detail["is_bookmarked"] is True
        assert [a["id"] for a in adm_detail["annotations"]] == ["leg_ann_1"]


def test_profile_admin_users_and_last_admin_protection(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    adm1 = {"X-BDNews-Test-User": "admin:u_adm1:admin@example.com:Admin One"}
    adm2 = {"X-BDNews-Test-User": "admin:u_adm2:admin2@example.com:Admin Two"}
    mem1 = {"X-BDNews-Test-User": "member:u_mem1:mem1@example.com:Member One"}

    with TestClient(app) as client:
        # Ensure profiles exist
        assert client.get("/api/auth/me", headers=adm1).json()["user"]["role"] == "admin"
        assert client.get("/api/auth/me", headers=mem1).json()["user"]["role"] == "member"

        # Profile update
        prof = client.patch(
            "/api/auth/profile",
            json={
                "display_name": "Nadia Rahman",
                "study_focus": "47th BCS",
                "bio": "Focus on macroeconomics",
            },
            headers=mem1,
        )
        assert prof.status_code == 200
        assert prof.json()["display_name"] == "Nadia Rahman"
        assert prof.json()["study_focus"] == "47th BCS"

        # Cannot delete or demote the last active Admin
        assert client.delete("/api/auth/account", headers=adm1).status_code == 400
        assert (
            client.patch(
                "/api/admin/users/u_adm1",
                json={"role": "member"},
                headers=adm1,
            ).status_code
            == 400
        )

        # Promote mem1 to Admin, now adm1 can demote or delete adm2 cleanly
        promoted = client.patch(
            "/api/admin/users/u_mem1",
            json={"role": "admin"},
            headers=adm1,
        )
        assert promoted.status_code == 200
        assert promoted.json()["role"] == "admin"

        assert client.get("/api/auth/me", headers=adm2).status_code == 200
        users_list = client.get("/api/admin/users", headers=adm1).json()
        assert len(users_list) == 3

        # Admin creates Personal Editorial for mem1 and then deletes mem1 -> cascades cleanly
        pers = client.post(
            "/api/editorials/manual",
            json={
                "title": "Member Personal",
                "source_name": "Note",
                "scope": "bangladesh",
                "body_text": "Private essay paragraph.",
                "visibility": "personal",
            },
            headers=mem1,
        ).json()
        assert client.delete("/api/auth/account", headers=mem1).status_code == 204
        assert client.get(f"/api/editorials/{pers['id']}", headers=adm1).status_code == 404


@respx.mock
def test_neon_jwks_jwt_verification_and_account_states(tmp_path: Path) -> None:
    private_key = Ed25519PrivateKey.generate()
    public_jwk = json.loads(jwt.algorithms.OKPAlgorithm.to_jwk(private_key.public_key()))
    public_jwk["kid"] = "k1"
    public_jwk["use"] = "sig"
    public_jwk["alg"] = "EdDSA"

    issuer = "https://auth.example.test/neondb/auth"
    jwks_url = f"{issuer}/.well-known/jwks.json"
    respx.get(jwks_url).mock(
        return_value=httpx.Response(200, json={"keys": [public_jwk]})
    )

    verifier = NeonJwtVerifier(jwks_url, issuer_url=issuer)
    app = _make_app(
        tmp_path,
        auth_config=AuthConfig(
            neon_auth_url=issuer,
            jwks_url=jwks_url,
            admin_emails=frozenset({"boss@example.com"}),
            local_bypass=False,
            allow_test_headers=False,
        ),
    )
    # Inject our verifier backed by respx-mocked JWKS endpoint
    app.state.auth_service.verifier = verifier

    now = datetime.now(UTC)
    admin_token = jwt.encode(
        {
            "sub": "neon_u_admin",
            "email": "boss@example.com",
            "name": "Boss Admin",
            "iss": issuer,
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
        private_key,
        algorithm="EdDSA",
        headers={"kid": "k1"},
    )
    member_token = jwt.encode(
        {
            "sub": "neon_u_member",
            "email": "student@example.com",
            "name": "Student",
            "iss": "https://auth.example.test",
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
        private_key,
        algorithm="EdDSA",
        headers={"kid": "k1"},
    )
    expired_token = jwt.encode(
        {
            "sub": "neon_u_member",
            "email": "student@example.com",
            "iss": issuer,
            "exp": int((now - timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="EdDSA",
        headers={"kid": "k1"},
    )
    bad_issuer_token = jwt.encode(
        {
            "sub": "neon_u_member",
            "email": "student@example.com",
            "iss": "https://evil.example.net",
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="EdDSA",
        headers={"kid": "k1"},
    )

    with TestClient(app) as client:
        # Runtime auth discovery
        cfg = client.get("/api/auth/config").json()
        assert cfg == {"auth_mode": "neon", "neon_auth_url": issuer}

        # Valid Admin & Member tokens
        me_adm = client.get("/api/auth/me", headers={"Authorization": f"Bearer {admin_token}"})
        assert me_adm.status_code == 200
        assert me_adm.json()["user"]["role"] == "admin"

        me_mem = client.get("/api/auth/me", headers={"Authorization": f"Bearer {member_token}"})
        assert me_mem.status_code == 200
        assert me_mem.json()["user"]["role"] == "member"

        # Invalid/expired/wrong-issuer tokens -> 401
        assert (
            client.get(
                "/api/auth/me", headers={"Authorization": f"Bearer {expired_token}"}
            ).status_code
            == 401
        )
        assert (
            client.get(
                "/api/auth/me", headers={"Authorization": f"Bearer {bad_issuer_token}"}
            ).status_code
            == 401
        )
        assert (
            client.get(
                "/api/auth/me",
                headers={"Authorization": "Bearer tampered.jwt.sig"},
            ).status_code
            == 401
        )

        # Deactivating user blocks future requests with 403
        deact = client.patch(
            "/api/admin/users/neon_u_member",
            json={"is_active": False},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert deact.status_code == 200
        assert (
            client.get(
                "/api/auth/me",
                headers={"Authorization": f"Bearer {member_token}"},
            ).status_code
            == 403
        )
