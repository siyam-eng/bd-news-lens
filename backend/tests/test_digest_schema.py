"""End-to-end offline pipeline test validating generated digest.json against DigestV1."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import respx
from google.genai import types

from bdnews.models import ClusterAnalysisItem, DigestV1
from bdnews.pipeline.analyze import BatchAnalysisResponse
from bdnews.pipeline.runner import run_pipeline

FIXTURES = Path(__file__).parent / "fixtures"


class _MockGenAIModels:
    def embed_content(
        self, *, model: str, contents: list[types.Content], config: object
    ) -> object:
        # Place Bangladesh Bank / নীতি সুদহার articles together; others orthogonal
        vectors = []
        for entry in contents:
            text = (entry.parts[0].text or "") if entry.parts else ""
            if "বাংলাদেশ ব্যাংক" in text or "Bangladesh Bank" in text:
                vectors.append(SimpleNamespace(values=[1.0, 0.0, 0.0, 0.0]))
            else:
                vectors.append(SimpleNamespace(values=[0.0, 1.0, 0.0, 0.0]))
        return SimpleNamespace(embeddings=vectors)

    def generate_content(self, *, model: str, contents: str, config: object) -> object:
        cids = [
            line.split()[2]
            for line in contents.splitlines()
            if line.startswith("=== CLUSTER ")
        ]
        items = [
            ClusterAnalysisItem(
                cluster_id=cid,
                headline_en="Bangladesh Bank hikes policy rate to curb inflation",
                headline_bn="মূল্যস্ফীতি নিয়ন্ত্রণে নীতি সুদহার বাড়াল বাংলাদেশ ব্যাংক",
                summary_en="Bangladesh Bank raised the policy rate by 50 bps on Wednesday.",
                summary_bn="বুধবার নীতি সুদহার ৫০ বেসিস পয়েন্ট বাড়িয়েছে বাংলাদেশ ব্যাংক।",
                topic="Economy",
                significance=5,
                is_low_value=False,
                framing_en=["Prothom Alo and The Daily Star both foreground inflation control."],
                framing_bn=["প্রথম আলো ও দ্য ডেইলি স্টার মূল্যস্ফীতি নিয়ন্ত্রণকে প্রাধান্য দিয়েছে।"],
            )
            for cid in cids
        ]
        return SimpleNamespace(parsed=BatchAnalysisResponse(items=items))


@respx.mock
def test_end_to_end_offline_pipeline_exports_valid_digest_v1(
    tmp_path: Path,
    monkeypatch: object,
) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    cfg_path = tmp_path / "config" / "sources.yaml"
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_text(
        """
llm:
  embedding_model: gemini-embedding-2
  primary_model: gemini-4-neon
  fallback_model: gemini-4-hydrogen
perspectives:
  mainstream_liberal:
    label_en: "Mainstream Civic"
    label_bn: "মূলধারা"
    color: "#2563eb"
sources:
  - id: prothom_alo
    name: "Prothom Alo"
    name_bn: "প্রথম আলো"
    language: bn
    category: bangla_daily
    perspective: mainstream_liberal
    weight: 1.3
    rss_urls:
      - "https://www.prothomalo.com/feed"
    homepage_url: "https://www.prothomalo.com/"
    fetch_lead_snippet: false
  - id: daily_star
    name: "The Daily Star"
    name_bn: "দ্য ডেইলি স্টার"
    language: en
    category: english_daily
    perspective: mainstream_liberal
    weight: 1.3
    rss_urls:
      - "https://www.thedailystar.net/frontpage/rss.xml"
    homepage_url: null
    fetch_lead_snippet: false
""",
        encoding="utf-8",
    )

    rss_bn = (FIXTURES / "rss_bangla_sample.xml").read_bytes()
    rss_en = (FIXTURES / "rss_english_sample.xml").read_bytes()
    home_bn = (FIXTURES / "homepage_bangla_sample.html").read_text(encoding="utf-8")

    respx.get("https://www.prothomalo.com/feed").mock(
        return_value=httpx.Response(200, content=rss_bn)
    )
    respx.get("https://www.prothomalo.com/").mock(return_value=httpx.Response(200, text=home_bn))
    respx.get("https://www.thedailystar.net/frontpage/rss.xml").mock(
        return_value=httpx.Response(200, content=rss_en)
    )

    stages: list[str] = []
    export_dir = tmp_path / "export"

    digest = run_pipeline(
        config_path=cfg_path,
        db_path=tmp_path / "data" / "news.db",
        export_dir=export_dir,
        genai_client=SimpleNamespace(models=_MockGenAIModels()),
        polite_delay_s=0.0,
        retry_delays=(0.0,),
        stage_callback=lambda stage, _detail: stages.append(stage),
        now_utc=now,
    )

    assert stages == ["ingesting", "clustering", "ranking", "analyzing", "exporting", "idle"]
    assert digest.llm_mode == "full"
    assert digest.models_used.embedding == "gemini-embedding-2"
    assert digest.models_used.analysis == "gemini-4-neon"
    assert digest.stats.sources_synced == 2
    assert digest.stats.stories_total >= 2

    # Atomic digest.json and archive file both exist and validate strictly against DigestV1
    digest_file = export_dir / "digest.json"
    archive_file = export_dir / "archive" / "2026-11-25.json"
    assert digest_file.is_file()
    assert archive_file.is_file()

    validated = DigestV1.model_validate_json(digest_file.read_text(encoding="utf-8"))
    assert validated.stories[0].rank == 1
    assert validated.stories[0].coverage.bangla_count >= 1
    assert validated.stories[0].coverage.english_count >= 1
