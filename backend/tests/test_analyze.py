"""Tests for batched Gemini framing analysis, caching, and 3-tier fallback."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from bdnews.config import AppConfig, LLMConfig, PerspectiveMeta, SourceConfig
from bdnews.models import (
    Cluster,
    ClusterAnalysisItem,
    NormalizedArticle,
    RankedCluster,
    ScoreBreakdown,
)
from bdnews.pipeline.analyze import (
    BatchAnalysisResponse,
    analyze_clusters,
    select_clusters_for_analysis,
)
from bdnews.pipeline.genai_client import create_genai_client
from bdnews.storage import NewsStore


def _cfg(batch_size: int = 6) -> AppConfig:
    return AppConfig(
        llm=LLMConfig(
            api_key="test-key",
            primary_model="gemini-4-neon",
            fallback_model="gemini-4-hydrogen",
            batch_size=batch_size,
        ),
        perspectives={
            "mainstream_liberal": PerspectiveMeta(
                label_en="Mainstream", label_bn="মূলধারা", color="#2563eb"
            ),
            "business_economic": PerspectiveMeta(
                label_en="Business", label_bn="ব্যবসা", color="#7c3aed"
            ),
        },
        sources=[
            SourceConfig(
                id="prothom_alo",
                name="Prothom Alo",
                name_bn="প্রথম আলো",
                language="bn",
                category="bangla_daily",
                perspective="mainstream_liberal",
                weight=1.3,
                homepage_url="https://www.prothomalo.com/",
            ),
            SourceConfig(
                id="tbs_news",
                name="The Business Standard",
                name_bn="টিবিএস",
                language="en",
                category="business",
                perspective="business_economic",
                weight=1.2,
                homepage_url="https://www.tbsnews.net/",
            ),
        ],
    )


def _ranked(idx: int, *, is_blindspot: bool = False) -> RankedCluster:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    arts = [
        NormalizedArticle(
            id=f"bn_{idx}",
            source_id="prothom_alo",
            org_group="prothom_alo",
            language="bn",
            url=f"https://prothomalo.com/{idx}",
            title=f"শিরোনাম {idx}",
            snippet="বাংলাদেশ ব্যাংক নীতি সুদহার বাড়িয়েছে।",
            published_at=now,
            fetched_at=now,
        ),
        NormalizedArticle(
            id=f"en_{idx}",
            source_id="tbs_news",
            org_group="tbs_news",
            language="en",
            url=f"https://tbsnews.net/{idx}",
            title=f"Headline {idx}",
            snippet="Bangladesh Bank raised policy rate by 50 bps.",
            published_at=now,
            fetched_at=now,
        ),
    ]
    return RankedCluster(
        cluster=Cluster(cluster_id=f"c_{idx}", articles=arts),
        importance_score=90.0 - idx,
        score_breakdown=ScoreBreakdown(
            breadth=30.0, diversity=15.0, prominence=15.0, recency=12.0, impact=7.0
        ),
        is_blindspot=is_blindspot,
        blindspot_type="single_perspective" if is_blindspot else None,
        blindspot_label_en="Single Perspective" if is_blindspot else None,
        blindspot_label_bn="একক দৃষ্টিভঙ্গি" if is_blindspot else None,
    )


class _QuotaError(Exception):
    def __init__(self, msg: str = "429 RESOURCE_EXHAUSTED") -> None:
        super().__init__(msg)
        self.code = 429


class _FakeModels:
    def __init__(self, fail_models: set[str] | None = None) -> None:
        self.fail_models = fail_models or set()
        self.calls: list[tuple[str, list[str]]] = []

    def generate_content(self, *, model: str, contents: str, config: object) -> object:
        # Extract cluster_ids mentioned in prompt
        cids = [
            line.split()[2]
            for line in contents.splitlines()
            if line.startswith("=== CLUSTER ")
        ]
        self.calls.append((model, cids))
        if model in self.fail_models:
            raise _QuotaError(f"429 RESOURCE_EXHAUSTED on {model}")

        items = [
            ClusterAnalysisItem(
                cluster_id=cid,
                headline_en=f"Policy update {cid}",
                headline_bn=f"নীতি আপডেট {cid}",
                summary_en="Central bank adjusted rates. Markets reacted steadily.",
                summary_bn="কেন্দ্রীয় ব্যাংক সুদহার সমন্বয় করেছে। বাজারে স্থিতিশীল প্রতিক্রিয়া দেখা গেছে।",
                topic="Economy",
                significance=4,
                is_low_value=False,
                framing_en=["Prothom Alo led with inflation; TBS focused on borrowing cost."],
                framing_bn=["প্রথম আলো মূল্যস্ফীতি ও টিবিএস ঋণ ব্যয়কে গুরুত্ব দিয়েছে।"],
            )
            for cid in cids
        ]
        return SimpleNamespace(parsed=BatchAnalysisResponse(items=items))


def test_select_clusters_includes_top_plus_extra_blindspots() -> None:
    ranked = [_ranked(i, is_blindspot=(i in {2, 27, 29, 32})) for i in range(35)]
    selected = select_clusters_for_analysis(ranked, max_top=25, max_blindspots=2)
    assert len(selected) == 27
    assert [rc.cluster.cluster_id for rc in selected[-2:]] == ["c_27", "c_29"]


def test_batching_and_sqlite_cache_hits(tmp_path: Path) -> None:
    cfg = _cfg(batch_size=2)
    ranked = [_ranked(i) for i in range(3)]
    fake_models = _FakeModels()
    fake_client = SimpleNamespace(models=fake_models)

    with NewsStore(tmp_path / "news.db") as store:
        res1 = analyze_clusters(
            ranked,
            store,
            cfg,
            client=fake_client,
            retry_delays=(0.0,),
            inter_batch_delay_s=0.0,
        )
        assert res1.llm_mode == "full"
        assert res1.analysis_model_used == "gemini-4-neon"
        assert res1.api_calls_made == 2  # 3 items / batch_size=2 -> 2 calls
        assert res1.cache_hits == 0
        assert res1.stories_analyzed == 3

        # Re-run unchanged clusters -> 0 API calls, 3 cache hits
        res2 = analyze_clusters(
            ranked,
            store,
            cfg,
            client=fake_client,
            retry_delays=(0.0,),
            inter_batch_delay_s=0.0,
        )
        assert res2.api_calls_made == 0
        assert res2.cache_hits == 3
        assert len(fake_models.calls) == 2


def test_three_tier_degradation_neon_to_hydrogen_to_no_llm(tmp_path: Path) -> None:
    cfg = _cfg(batch_size=6)
    ranked = [_ranked(0), _ranked(1)]

    # Neon fails (429) -> Hydrogen succeeds
    fake_client_t2 = SimpleNamespace(models=_FakeModels(fail_models={"gemini-4-neon"}))
    with NewsStore(tmp_path / "t2.db") as store:
        res_t2 = analyze_clusters(
            ranked,
            store,
            cfg,
            client=fake_client_t2,
            retry_delays=(0.0,),
            inter_batch_delay_s=0.0,
        )
        assert res_t2.llm_mode == "fallback_model"
        assert res_t2.analysis_model_used == "gemini-4-hydrogen"
        assert res_t2.stories_analyzed == 2

    # Both Neon and Hydrogen fail -> degrades cleanly to no_llm
    fake_client_t3 = SimpleNamespace(
        models=_FakeModels(fail_models={"gemini-4-neon", "gemini-4-hydrogen"})
    )
    with NewsStore(tmp_path / "t3.db") as store:
        res_t3 = analyze_clusters(
            ranked,
            store,
            cfg,
            client=fake_client_t3,
            retry_delays=(0.0,),
            inter_batch_delay_s=0.0,
        )
        assert res_t3.llm_mode == "no_llm"
        assert res_t3.analysis_model_used is None
        assert res_t3.stories_analyzed == 0


def test_create_genai_client_bounds_timeout_and_disables_hidden_retries() -> None:
    cfg = _cfg()
    client = create_genai_client(cfg)
    http_opts = client._api_client._http_options
    assert http_opts.timeout == cfg.llm.timeout_seconds * 1000
    assert http_opts.retry_options is not None
    assert http_opts.retry_options.attempts == 1
