"""Tests for FastAPI local server endpoints and single-flight refresh lock."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from pathlib import Path

from fastapi.testclient import TestClient

from bdnews.server import create_app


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


def test_status_and_single_flight_refresh_lock(tmp_path: Path) -> None:
    cfg_path = tmp_path / "sources.yaml"
    _write_min_sources(cfg_path)
    export_dir = tmp_path / "export"
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<h1>BD News Lens</h1>", encoding="utf-8")

    started_evt = threading.Event()
    release_evt = threading.Event()

    async def fake_run(
        *,
        config_path: Path,
        db_path: Path,
        export_dir: Path,
        no_llm: bool,
        stage_callback: Callable[[str, str | None], None],
    ) -> None:
        stage_callback("clustering", "Working")
        started_evt.set()
        while not release_evt.is_set():
            await asyncio.sleep(0.01)
        (export_dir / "digest.json").write_text('{"schema_version": 1}', encoding="utf-8")

    app = create_app(
        config_path=cfg_path,
        db_path=tmp_path / "news.db",
        export_dir=export_dir,
        static_dir=static_dir,
        run_fn=fake_run,
    )

    with TestClient(app) as client:
        status_resp = client.get("/api/status")
        assert status_resp.status_code == 200
        status_data = status_resp.json()
        assert status_data["mode"] == "local"
        assert status_data["refreshing"] is False
        assert status_data["stage"] == "idle"

        # First refresh acquires lock -> 202
        r1 = client.post("/api/refresh", json={"no_llm": True})
        assert r1.status_code == 202
        assert r1.json()["started"] is True
        assert started_evt.wait(timeout=2.0)

        # Second concurrent refresh -> 409 Conflict
        r2 = client.post("/api/refresh", json={"no_llm": True})
        assert r2.status_code == 409

        # Release background task and poll until idle
        release_evt.set()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            cur = client.get("/api/status").json()
            if not cur["refreshing"]:
                break
            time.sleep(0.02)

        final_status = client.get("/api/status").json()
        assert final_status["refreshing"] is False
        assert final_status["stage"] == "idle"
        assert final_status["last_run_at"] is not None

        # Static index and /data/digest.json are both served
        assert client.get("/").status_code == 200
        assert client.get("/data/digest.json").json() == {"schema_version": 1}
