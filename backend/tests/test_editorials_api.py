"""End-to-end FastAPI tests for all 13 BCS Editorial & Annotation Studio REST endpoints."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path

import httpx
import respx
from fastapi.testclient import TestClient

from bdnews.editorials.config import EditorialsConfig
from bdnews.editorials.storage import EditorialStore
from bdnews.server import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
EDITORIALS_YAML = REPO_ROOT / "config" / "editorials.yaml"


def _write_min_sources(path: Path) -> None:
    path.write_text(
        """
perspectives:
  mainstream_liberal:
    label_en: "Mainstream"
    label_bn: "মূলধারা"
    color: "#2563eb"
sources:
  - id: daily_star
    name: "The Daily Star"
    name_bn: "দ্য ডেইলি স্টার"
    language: en
    category: english_daily
    perspective: mainstream_liberal
    homepage_url: "https://www.thedailystar.net/"
""",
        encoding="utf-8",
    )


def test_editorials_and_annotations_full_rest_contract(tmp_path: Path) -> None:
    sources_cfg = tmp_path / "sources.yaml"
    _write_min_sources(sources_cfg)
    export_dir = tmp_path / "export"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<h1>OK</h1>", encoding="utf-8")

    started_evt = threading.Event()
    release_evt = threading.Event()

    async def fake_editorial_fetch(cfg: EditorialsConfig, store: EditorialStore) -> None:
        started_evt.set()
        while not release_evt.is_set():
            await asyncio.sleep(0.01)

    app = create_app(
        config_path=sources_cfg,
        db_path=tmp_path / "news.db",
        export_dir=export_dir,
        static_dir=static_dir,
        editorials_config_path=EDITORIALS_YAML,
        editorials_db_path=tmp_path / "editorials.db",
        editorials_fetch_fn=fake_editorial_fetch,
    )

    with TestClient(app) as client:
        # 1. GET /api/editorials/meta
        meta = client.get("/api/editorials/meta")
        assert meta.status_code == 200
        meta_json = meta.json()
        assert meta_json["refreshing"] is False
        assert len(meta_json["themes"]) == 6
        assert len(meta_json["sources"]) == 11

        # 3. POST /api/editorials/refresh (202 + 409 lock)
        r1 = client.post("/api/editorials/refresh")
        assert r1.status_code == 202
        assert r1.json() == {"started": True}
        assert started_evt.wait(timeout=2.0)

        r2 = client.post("/api/editorials/refresh")
        assert r2.status_code == 409

        release_evt.set()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if not client.get("/api/editorials/meta").json()["refreshing"]:
                break
            time.sleep(0.02)
        assert client.get("/api/editorials/meta").json()["last_run_at"] is not None

        # 4. POST /api/editorials/manual -> 201
        manual_resp = client.post(
            "/api/editorials/manual",
            json={
                "title": "LDC Graduation and Export Diversification",
                "source_name": "Policy Insights BD",
                "scope": "bangladesh",
                "author": "Dr. Rahman",
                "published_at": "2026-12-03T10:00:00Z",
                "body_text": (
                    "Bangladesh Bank and policymakers must prepare for LDC graduation.\n\n"
                    "RMG accounts for over 80 percent of exports, making diversification urgent."
                ),
            },
        )
        assert manual_resp.status_code == 201
        art = manual_resp.json()
        art_id = art["id"]
        assert art["is_manual"] is True
        assert "economy_ldc" in art["themes"]
        assert len(art["paragraphs"]) == 2

        # 2. GET /api/editorials with filters
        list_resp = client.get(
            "/api/editorials",
            params={"scope": "bangladesh", "theme": "economy_ldc", "unread": "true", "q": "RMG"},
        )
        assert list_resp.status_code == 200
        assert list_resp.json()["total"] == 1
        assert list_resp.json()["articles"][0]["id"] == art_id

        # 6. GET /api/editorials/{article_id}
        assert client.get(f"/api/editorials/{art_id}").status_code == 200
        assert client.get("/api/editorials/nonexistent").status_code == 404

        # 7. PATCH /api/editorials/{article_id}
        patch_ed = client.patch(
            f"/api/editorials/{art_id}",
            json={"is_read": True, "is_bookmarked": True},
        )
        assert patch_ed.status_code == 200
        assert patch_ed.json()["is_read"] is True
        assert patch_ed.json()["is_bookmarked"] is True
        assert (
            client.patch("/api/editorials/nonexistent", json={"is_read": True}).status_code == 404
        )

        # Filter by bookmarked=true and unread=false
        bm_resp = client.get("/api/editorials", params={"bookmarked": "true", "unread": "false"})
        assert bm_resp.json()["total"] == 1

        # 10. POST /api/annotations (201, 404, 422)
        assert (
            client.post(
                "/api/annotations",
                json={
                    "article_id": "missing",
                    "paragraph_index": 0,
                    "start_offset": 0,
                    "end_offset": 5,
                    "quote_text": "Hello",
                    "note_type": "note",
                },
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/annotations",
                json={
                    "article_id": art_id,
                    "paragraph_index": 9,
                    "start_offset": 0,
                    "end_offset": 5,
                    "quote_text": "Hello",
                    "note_type": "note",
                },
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/annotations",
                json={
                    "article_id": art_id,
                    "paragraph_index": 1,
                    "start_offset": 0,
                    "end_offset": 999,
                    "quote_text": "Hello",
                    "note_type": "data_stat",
                },
            ).status_code
            == 422
        )

        ann_resp = client.post(
            "/api/annotations",
            json={
                "article_id": art_id,
                "paragraph_index": 1,
                "start_offset": 0,
                "end_offset": 39,
                "quote_text": "RMG accounts for over 80 percent of exp",
                "note_type": "data_stat",
                "theme_id": "economy_ldc",
                "note_body": "Export concentration figure.",
            },
        )
        assert ann_resp.status_code == 201
        ann_id = ann_resp.json()["id"]

        # 9. GET /api/annotations
        anns = client.get(
            "/api/annotations", params={"theme": "economy_ldc", "note_type": "data_stat"}
        )
        assert anns.status_code == 200
        assert anns.json()["total"] == 1
        assert (
            anns.json()["annotations"][0]["article_title"]
            == "LDC Graduation and Export Diversification"
        )

        # 11. PATCH /api/annotations/{id} preserving / explicitly clearing theme_id: null
        p1 = client.patch(
            f"/api/annotations/{ann_id}",
            json={"note_body": "Updated note body."},
        )
        assert p1.status_code == 200
        assert p1.json()["theme_id"] == "economy_ldc"

        p2 = client.patch(
            f"/api/annotations/{ann_id}",
            json={"theme_id": None},
        )
        assert p2.status_code == 200
        assert p2.json()["theme_id"] is None
        assert client.patch("/api/annotations/missing", json={"note_body": "x"}).status_code == 404

        # 13. GET /api/annotations/export.md
        exp = client.get("/api/annotations/export.md")
        assert exp.status_code == 200
        assert exp.headers["content-type"].startswith("text/markdown")
        assert 'filename="bcs-essay-notebook.md"' in exp.headers["content-disposition"]
        assert "# BCS Essay Notebook" in exp.text
        assert "## Untagged / General" in exp.text
        assert "Updated note body." in exp.text

        # 12. DELETE /api/annotations/{id}
        assert client.delete(f"/api/annotations/{ann_id}").status_code == 204
        assert client.delete(f"/api/annotations/{ann_id}").status_code == 404

        # 8. DELETE /api/editorials/{id}
        assert client.delete(f"/api/editorials/{art_id}").status_code == 204
        assert client.delete(f"/api/editorials/{art_id}").status_code == 404


@respx.mock
def test_import_url_endpoint_preview_save_and_error_codes(tmp_path: Path) -> None:
    sources_cfg = tmp_path / "sources.yaml"
    _write_min_sources(sources_cfg)
    export_dir = tmp_path / "export"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<h1>OK</h1>", encoding="utf-8")

    app = create_app(
        config_path=sources_cfg,
        db_path=tmp_path / "news.db",
        export_dir=export_dir,
        static_dir=static_dir,
        editorials_config_path=EDITORIALS_YAML,
        editorials_db_path=tmp_path / "editorials.db",
    )

    respx.get("https://example.org/climate-essay").mock(
        return_value=httpx.Response(
            200,
            text=(
                "<html><head><title>Climate Finance Gap</title></head><body><article>"
                "<p>Loss and Damage funding remains inadequate for delta nations "
                "facing cyclones and salinity.</p>"
                "<p>Renewable energy transition requires concessional financing.</p>"
                "</article></body></html>"
            ),
        )
    )
    respx.get("https://example.org/empty-page").mock(
        return_value=httpx.Response(200, text="<html><body></body></html>")
    )
    respx.get("https://example.org/upstream-500").mock(
        return_value=httpx.Response(500, text="Server Error")
    )

    with TestClient(app) as client:
        # Invalid URL -> 422
        bad = client.post("/api/editorials/import-url", json={"url": "ftp://invalid.local/1"})
        assert bad.status_code == 422

        # Empty extracted text -> 422
        empty = client.post("/api/editorials/import-url", json={"url": "https://example.org/empty-page"})
        assert empty.status_code == 422

        # Upstream fetch error -> 502
        fail = client.post("/api/editorials/import-url", json={"url": "https://example.org/upstream-500"})
        assert fail.status_code == 502

        # Preview (save=false) -> 200
        prev = client.post(
            "/api/editorials/import-url",
            json={"url": "https://example.org/climate-essay", "save": False},
        )
        assert prev.status_code == 200
        assert prev.json()["title"] == "Climate Finance Gap"
        assert "climate_environment" in prev.json()["themes"]
        assert client.get("/api/editorials").json()["total"] == 0

        # Save (save=true) -> 201
        saved = client.post(
            "/api/editorials/import-url",
            json={"url": "https://example.org/climate-essay", "save": True},
        )
        assert saved.status_code == 201
        assert saved.json()["id"]
        assert client.get("/api/editorials").json()["total"] == 1


def test_cli_serve_defaults_editorials_to_sibling_paths(
    tmp_path: Path, monkeypatch: object
) -> None:
    import bdnews.cli as cli_mod

    captured: dict[str, object] = {}

    def fake_create_app(**kwargs: object) -> object:
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(cli_mod, "create_app", fake_create_app)  # type: ignore[attr-defined]
    monkeypatch.setattr(cli_mod.uvicorn, "run", lambda *_a, **_kw: None)  # type: ignore[attr-defined]

    cfg = tmp_path / "config" / "sources.yaml"
    cfg.parent.mkdir(parents=True)
    _write_min_sources(cfg)
    (cfg.parent / "editorials.yaml").write_text(
        EDITORIALS_YAML.read_text(encoding="utf-8"), encoding="utf-8"
    )
    db = tmp_path / "data" / "news.db"

    cli_mod.serve(
        config=cfg,
        db=db,
        export=tmp_path / "export",
        static_dir=tmp_path / "static",
    )
    assert captured["editorials_config_path"] is None
    assert captured["editorials_db_path"] is None


def test_grade_endpoint_and_editorial_triage_filters_and_sorting(tmp_path: Path) -> None:
    sources_cfg = tmp_path / "sources.yaml"
    _write_min_sources(sources_cfg)
    export_dir = tmp_path / "export"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<h1>OK</h1>", encoding="utf-8")

    started_evt = threading.Event()
    release_evt = threading.Event()

    async def fake_grade(
        store: EditorialStore,
        *,
        api_key: str | None,
        models: list[str],
        timeout_seconds: int,
        force_regrade: bool,
        max_articles: int,
    ) -> None:
        _ = (api_key, models, timeout_seconds, force_regrade, max_articles)
        started_evt.set()
        while not release_evt.is_set():
            await asyncio.sleep(0.01)

    app = create_app(
        config_path=sources_cfg,
        db_path=tmp_path / "news.db",
        export_dir=export_dir,
        static_dir=static_dir,
        editorials_config_path=EDITORIALS_YAML,
        editorials_db_path=tmp_path / "editorials.db",
        editorials_grade_fn=fake_grade,
    )

    with TestClient(app) as client:
        # Insert two articles with distinctly different BCS relevance/depth
        high = client.post(
            "/api/editorials/manual",
            json={
                "title": "Bangladesh Bank Reform and LDC Graduation Strategy",
                "source_name": "The Daily Star",
                "scope": "bangladesh",
                "author": "Dr. Fahmida Khatun",
                "body_text": (
                    "Bangladesh's LDC graduation requires banking reform "
                    "and export diversification.\n\n"
                    "World Bank and IMF data show inflation at 9.8% and NPLs at 12 percent.\n\n"
                    "However, structural governance reforms and central bank "
                    "autonomy are essential.\n\n"
                    "Dr. Fahmida Khatun is Executive Director at CPD and an economist."
                ),
            },
        )
        assert high.status_code == 201
        high_data = high.json()
        assert high_data["grade"] is not None
        assert high_data["grade"]["bd_relevance"] >= 70

        low = client.post(
            "/api/editorials/manual",
            json={
                "title": "City Council Debate in Madrid",
                "source_name": "Local Column",
                "scope": "international",
                "body_text": "Madrid municipal councillors argued over parking meters on Monday.",
            },
        )
        assert low.status_code == 201
        low_data = low.json()
        assert low_data["grade"]["total_score"] < high_data["grade"]["total_score"]

        # Default sort is by total_score DESC
        sorted_resp = client.get("/api/editorials", params={"sort": "score"}).json()
        assert sorted_resp["articles"][0]["id"] == high_data["id"]

        # Filter by bcs_paper & min_score
        filtered_resp = client.get(
            "/api/editorials",
            params={"bcs_paper": "bd_affairs", "min_score": high_data["grade"]["total_score"]},
        ).json()
        assert filtered_resp["total"] == 1
        assert filtered_resp["articles"][0]["id"] == high_data["id"]

        # POST /api/editorials/grade single-flight 202 + 409 lock
        g1 = client.post("/api/editorials/grade", json={"force_regrade": False})
        assert g1.status_code == 202
        assert started_evt.wait(timeout=2.0)

        g2 = client.post("/api/editorials/grade")
        assert g2.status_code == 409

        release_evt.set()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            meta = client.get("/api/editorials/meta").json()
            if not meta["grading"]:
                break
            time.sleep(0.02)
        meta_final = client.get("/api/editorials/meta").json()
        assert meta_final["grading"] is False
        assert meta_final["llm_grading_available"] is True
        assert meta_final["total_articles_count"] == 2


def test_patch_editorial_markdown_edits_and_reanchors_annotations(tmp_path: Path) -> None:
    sources_cfg = tmp_path / "sources.yaml"
    _write_min_sources(sources_cfg)
    export_dir = tmp_path / "export"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<h1>OK</h1>", encoding="utf-8")

    app = create_app(
        config_path=sources_cfg,
        db_path=tmp_path / "news.db",
        export_dir=export_dir,
        static_dir=static_dir,
        editorials_config_path=EDITORIALS_YAML,
        editorials_db_path=tmp_path / "editorials.db",
    )

    with TestClient(app) as client:
        created = client.post(
            "/api/editorials/manual",
            json={
                "title": "Original Title",
                "source_name": "The Daily Star",
                "scope": "bangladesh",
                "body_text": (
                    "## Section One\n\n"
                    "Bangladesh Bank raised **policy rates** to curb inflation."
                ),
            },
        )
        assert created.status_code == 201
        art_id = created.json()["id"]

        # Paragraph 1 visible plain text is:
        # "Bangladesh Bank raised policy rates to curb inflation."
        ann = client.post(
            "/api/annotations",
            json={
                "article_id": art_id,
                "paragraph_index": 1,
                "start_offset": 23,
                "end_offset": 35,
                "quote_text": "policy rates",
                "note_type": "policy_concept",
                "note_body": "Monetary tightening instrument",
            },
        )
        assert ann.status_code == 201

        # Insert a new heading above paragraph 1 and italicize another word -> note re-anchors!
        edited = client.patch(
            f"/api/editorials/{art_id}",
            json={
                "title": "Updated Markdown Title",
                "body_markdown": (
                    "## Section One\n\n"
                    "### Monetary Overview\n\n"
                    "Bangladesh Bank raised **policy rates** to curb *inflation*."
                ),
            },
        )
        assert edited.status_code == 200
        body = edited.json()
        assert body["title"] == "Updated Markdown Title"
        assert len(body["paragraphs"]) == 3
        assert body["annotations"][0]["paragraph_index"] == 2
        assert body["annotations"][0]["start_offset"] == 23
        assert body["annotations"][0]["end_offset"] == 35
        assert body["annotations"][0]["quote_text"] == "policy rates"


