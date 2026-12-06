"""Direct unit tests for the deep Gemini/Gemma LLM cascade, embeddings, settings, and cooldowns."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fake_transport import FakeModelError, FakeModelTransport, InMemoryCooldownStore
from pydantic import BaseModel

from bdnews.config import (
    DEFAULT_ANALYSIS_MODELS,
    AppConfig,
    LLMConfig,
    PerspectiveMeta,
    SourceConfig,
    load_config,
)
from bdnews.editorials.grader import grade_editorials_with_llm
from bdnews.editorials.storage import EditorialStore
from bdnews.models import (
    Cluster,
    ClusterAnalysisItem,
    NormalizedArticle,
    RankedCluster,
    ScoreBreakdown,
)
from bdnews.pipeline.analyze import BatchAnalysisResponse, analyze_clusters
from bdnews.pipeline.genai_client import (
    CompositeCooldownStore,
    LazySqliteCooldownStore,
    l2_normalize,
    resolve_llm_settings,
    run_embedding_cascade,
    run_structured_batch_cascade,
)
from bdnews.storage import NewsStore


class _CascadeItem(BaseModel):
    item_id: str
    label: str


class _CascadeBatchResponse(BaseModel):
    items: list[_CascadeItem]


class _InMemoryEmbeddingStore:
    def __init__(self) -> None:
        self.vectors: dict[tuple[str, str], np.ndarray] = {}

    def get_missing_embedding_ids(
        self, article_ids: list[str] | tuple[str, ...], model: str
    ) -> list[str]:
        return [aid for aid in article_ids if (aid, model) not in self.vectors]

    def save_embeddings(
        self,
        vectors: dict[str, np.ndarray],
        model: str,
        now_utc: datetime | None = None,
    ) -> None:
        _ = now_utc
        for aid, vec in vectors.items():
            self.vectors[(aid, model)] = vec

    def load_embeddings(
        self, article_ids: list[str] | tuple[str, ...], model: str
    ) -> dict[str, np.ndarray]:
        return {
            aid: self.vectors[(aid, model)]
            for aid in article_ids
            if (aid, model) in self.vectors
        }


def _write_sources_yaml(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        """
llm:
  analysis_models:
    - gemini-4-neon
    - gemma-4-31b-it
  timeout_seconds: 37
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


def test_resolve_llm_settings_and_secret_hygiene(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config" / "sources.yaml"
    _write_sources_yaml(cfg_path)
    secret = "super-secret-gemini-api-key-value"

    key, models, timeout = resolve_llm_settings(cfg_path, env={"GEMINI_API_KEY": secret})
    assert key == secret
    assert models == ["gemini-4-neon", "gemma-4-31b-it"]
    assert timeout == 37

    # Secret must never appear in AppConfig repr or serialized model_dump.
    app_cfg = load_config(cfg_path, env={"GEMINI_API_KEY": secret})
    assert secret not in repr(app_cfg)
    assert secret not in str(app_cfg.model_dump())

    # no_llm flag and BDNEWS_NO_LLM override both suppress the API key.
    assert resolve_llm_settings(cfg_path, no_llm=True, env={"GEMINI_API_KEY": secret})[0] is None
    assert (
        resolve_llm_settings(
            cfg_path, env={"GEMINI_API_KEY": secret, "BDNEWS_NO_LLM": "1"}
        )[0]
        is None
    )

    # Missing config falls back to DEFAULT_ANALYSIS_MODELS and timeout=60.
    fallback_key, fallback_models, fallback_timeout = resolve_llm_settings(
        tmp_path / "missing.yaml", env={"GEMINI_API_KEY": secret}
    )
    assert fallback_key == secret
    assert fallback_models == DEFAULT_ANALYSIS_MODELS
    assert fallback_timeout == 60
    assert (
        resolve_llm_settings(None, env={"GEMINI_API_KEY": secret, "BDNEWS_NO_LLM": "true"})[0]
        is None
    )


def test_structured_cascade_retries_transient_vs_fast_fail_and_precooled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 12, 5, 1, 0, tzinfo=UTC)
    monkeypatch.setattr("bdnews.pipeline.genai_client.time.sleep", lambda _secs: None)

    # 1. Transient error retries before succeeding on the same model without cooldown.
    transient_transport = FakeModelTransport(
        generate_responses=[
            RuntimeError("temporary socket reset"),
            _CascadeBatchResponse(items=[_CascadeItem(item_id="i1", label="ok")]),
        ]
    )
    cooldowns = InMemoryCooldownStore()
    matched: dict[str, str] = {}
    res = run_structured_batch_cascade(
        ["i1"],
        models=["gemini-4-neon", "gemini-4-hydrogen"],
        transport=transient_transport,
        cooldown_store=cooldowns,
        system_instruction="sys",
        plain_json_guide="guide",
        response_schema=_CascadeBatchResponse,
        prompt_builder=lambda batch: ",".join(batch),
        item_id=lambda x: x,
        response_item_id=lambda r: r.item_id,
        on_match=lambda item, resp, _m: matched.__setitem__(item, resp.label),
        retry_delays=(0.01, 0.02),
        inter_batch_delay_s=0.0,
        now_utc=now,
    )
    assert matched == {"i1": "ok"}
    assert res.api_calls_made == 1
    assert len(transient_transport.generate_calls) == 2
    assert cooldowns.get_active_cooldowns(now_utc=now) == {}

    # 2. Fast-fail error (404) skips retries immediately, sets cooldown, and skips pre-cooled model.
    cooldowns.set_model_cooldown("cooled-model", now + timedelta(minutes=10), "rate_limit_minute")
    fast_fail_transport = FakeModelTransport(
        generate_responses=[
            FakeModelError("404 NOT_FOUND model retired", code=404),
            _CascadeBatchResponse(items=[_CascadeItem(item_id="i2", label="recovered")]),
        ]
    )
    matched2: dict[str, str] = {}
    res2 = run_structured_batch_cascade(
        ["i2"],
        models=["cooled-model", "retired-model", "healthy-model"],
        transport=fast_fail_transport,
        cooldown_store=cooldowns,
        system_instruction="sys",
        plain_json_guide="guide",
        response_schema=_CascadeBatchResponse,
        prompt_builder=lambda batch: ",".join(batch),
        item_id=lambda x: x,
        response_item_id=lambda r: r.item_id,
        on_match=lambda item, resp, _m: matched2.__setitem__(item, resp.label),
        retry_delays=(0.5, 1.0),
        inter_batch_delay_s=0.0,
        now_utc=now,
    )
    assert matched2 == {"i2": "recovered"}
    assert [m for m, _, _ in fast_fail_transport.generate_calls] == [
        "retired-model",
        "healthy-model",
    ]
    assert res2.last_model_used == "healthy-model"
    assert cooldowns.get_active_cooldowns(now_utc=now)["retired-model"][1] == "not_found"


def test_structured_cascade_gemma_400_fallback_fence_and_empty_batch_break() -> None:
    now = datetime(2026, 12, 5, 1, 30, tzinfo=UTC)
    cooldowns = InMemoryCooldownStore()

    def _handler(model: str, contents: str, _cfg: object) -> object:
        if model == "bad-id-model":
            return _CascadeBatchResponse(items=[_CascadeItem(item_id="wrong", label="skip")])
        if model == "gemma-4-31b-it":
            return (
                "Here is the output:\n"
                "```json\n"
                '{"items": [{"item_id": "a", "label": "from-gemma"}, '
                '{"item_id": "b", "label": "from-gemma"}]}\n'
                "```"
            )
        raise AssertionError(f"Unexpected model {model} for {contents}")

    transport = FakeModelTransport(
        reject_structured_models={"gemma-4-31b-it"},
        generate_handler=_handler,
    )
    matched: dict[str, str] = {}
    res = run_structured_batch_cascade(
        ["a", "b", "c", "d"],
        models=["bad-id-model", "gemma-4-31b-it"],
        transport=transport,
        cooldown_store=cooldowns,
        system_instruction="sys",
        plain_json_guide="guide",
        response_schema=_CascadeBatchResponse,
        prompt_builder=lambda batch: ",".join(batch),
        item_id=lambda x: x,
        response_item_id=lambda r: r.item_id,
        on_match=lambda item, resp, _m: matched.__setitem__(item, resp.label),
        batch_size=2,
        retry_delays=(),
        inter_batch_delay_s=0.0,
        now_utc=now,
    )
    # bad-id-model broke after batch 0 with empty_batch cooldown; gemma left c,d unmatched.
    assert cooldowns.get_active_cooldowns(now_utc=now)["bad-id-model"][1] == "empty_batch"
    assert matched == {"a": "from-gemma", "b": "from-gemma"}
    assert res.remaining == ["c", "d"]
    assert res.models_used == ["gemma-4-31b-it"]
    assert [m for m, _, _ in transport.generate_calls] == [
        "bad-id-model",
        "gemma-4-31b-it",  # structured rejected with 400
        "gemma-4-31b-it",  # plain-JSON fallback succeeds on batch [a, b]
        "gemma-4-31b-it",  # structured rejected with 400 on batch [c, d]
        "gemma-4-31b-it",  # plain-JSON fallback returns a,b only -> empty_batch break
    ]
    assert cooldowns.get_active_cooldowns(now_utc=now)["gemma-4-31b-it"][1] == "empty_batch"


def test_run_embedding_cascade_l2_norm_cache_cooldown_and_offline() -> None:
    now = datetime(2026, 12, 5, 2, 0, tzinfo=UTC)
    zero_vec = l2_normalize(np.zeros(4, dtype=np.float32))
    assert np.all(zero_vec == 0.0)

    emb_store = _InMemoryEmbeddingStore()
    cooldowns = InMemoryCooldownStore()
    transport = FakeModelTransport(
        embed_fail_models={"gemini-embedding-2"},
        embed_vectors_by_substring={
            "alpha": [3.0, 4.0, 0.0, 0.0],
            "beta": [0.0, 5.0, 12.0, 0.0],
        },
    )

    items = [("x1", "alpha"), ("x2", "beta")]
    vectors, model_used = run_embedding_cascade(
        items,
        embedding_models=["gemini-embedding-2", "gemini-embedding-001"],
        transport=transport,
        cooldown_store=cooldowns,
        embedding_store=emb_store,
        item_id=lambda item: item[0],
        text_builder=lambda item: item[1],
        inter_batch_delay_s=0.0,
        now_utc=now,
    )
    assert model_used == "gemini-embedding-001"
    assert vectors is not None
    assert float(np.linalg.norm(vectors["x1"])) == pytest.approx(1.0, abs=1e-5)
    assert float(np.linalg.norm(vectors["x2"])) == pytest.approx(1.0, abs=1e-5)
    assert cooldowns.is_model_in_cooldown("gemini-embedding-2", now_utc=now) is True

    # Adding a third item fetches only the missing ID from cache.
    items_with_x3 = [("x1", "alpha"), ("x2", "beta"), ("x3", "alpha")]
    calls_before = len(transport.embed_calls)
    vectors2, model_used2 = run_embedding_cascade(
        items_with_x3,
        embedding_models=["gemini-embedding-2", "gemini-embedding-001"],
        transport=transport,
        cooldown_store=cooldowns,
        embedding_store=emb_store,
        item_id=lambda item: item[0],
        text_builder=lambda item: item[1],
        inter_batch_delay_s=0.0,
        now_utc=now,
    )
    assert model_used2 == "gemini-embedding-001"
    assert vectors2 is not None and len(vectors2) == 3
    assert len(transport.embed_calls) == calls_before + 1
    assert len(transport.embed_calls[-1][1]) == 1  # Only x3 requested

    # All models failing / cooled returns (None, None).
    offline_transport = FakeModelTransport(embed_fail_models={"gemini-embedding-001"})
    off_vecs, off_model = run_embedding_cascade(
        [("z1", "gamma")],
        embedding_models=["gemini-embedding-2", "gemini-embedding-001"],
        transport=offline_transport,
        cooldown_store=cooldowns,
        embedding_store=emb_store,
        item_id=lambda item: item[0],
        text_builder=lambda item: item[1],
        inter_batch_delay_s=0.0,
        now_utc=now,
    )
    assert off_vecs is None and off_model is None

    # Empty items returns ({}, None) with no API calls.
    empty_vecs, empty_model = run_embedding_cascade(
        [],
        embedding_models=["gemini-embedding-001"],
        transport=offline_transport,
        cooldown_store=cooldowns,
        embedding_store=emb_store,
        item_id=lambda item: str(item),
        text_builder=lambda item: str(item),
        now_utc=now,
    )
    assert empty_vecs == {} and empty_model is None


def test_composite_cooldown_store_shares_cooldowns_between_news_and_editorials(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 5, 3, 0, tzinfo=UTC)
    news_db = tmp_path / "news.db"
    ed_db = tmp_path / "editorials.db"

    cfg = AppConfig(
        llm=LLMConfig(
            api_key="test-key",
            analysis_models=["gemini-4-neon", "gemini-4-hydrogen"],
            batch_size=4,
        ),
        perspectives={
            "mainstream_liberal": PerspectiveMeta(
                label_en="Mainstream", label_bn="মূলধারা", color="#2563eb"
            )
        },
        sources=[
            SourceConfig(
                id="daily_star",
                name="The Daily Star",
                name_bn="দ্য ডেইলি স্টার",
                language="en",
                category="english_daily",
                perspective="mainstream_liberal",
                homepage_url="https://www.thedailystar.net/",
            )
        ],
    )
    art = NormalizedArticle(
        id="n1",
        source_id="daily_star",
        org_group="daily_star",
        language="en",
        url="https://thedailystar.net/n1",
        title="Bangladesh monetary policy outlook",
        snippet="Policy rate held steady.",
        published_at=now,
        fetched_at=now,
    )
    ranked = [
        RankedCluster(
            cluster=Cluster(cluster_id="c_1", articles=[art]),
            importance_score=80.0,
            score_breakdown=ScoreBreakdown(
                breadth=25.0, diversity=15.0, prominence=15.0, recency=15.0, impact=10.0
            ),
        )
    ]

    with NewsStore(news_db) as news_store, EditorialStore(ed_db) as ed_store:
        ed_store.insert_scraped_article(
            article_id="ed_1",
            source_id="daily_star_views",
            source_name="The Daily Star",
            scope="bangladesh",
            language="en",
            url="https://example.org/ed-1",
            title="Bangladesh Banking Governance",
            author="Editorial Board",
            published_at=now,
            fetched_at=now,
            word_count=500,
            reading_time_min=3,
            summary="Banking governance editorial.",
            paragraphs=["Central bank independence supports macro stability."],
            themes=["economy_ldc"],
        )

        composite = CompositeCooldownStore([news_store, ed_store])

        # News analysis hits 429 on gemini-4-neon -> fallback to gemini-4-hydrogen.
        news_transport = FakeModelTransport(
            fail_generate_models={"gemini-4-neon"},
            generate_responses=[
                BatchAnalysisResponse(
                    items=[
                        ClusterAnalysisItem(
                            cluster_id="c_1",
                            headline_en="Monetary policy holds steady",
                            headline_bn="মুদ্রানীতি স্থিতিশীল",
                            summary_en="Policy rate held steady. Markets stayed calm.",
                            summary_bn="নীতি সুদহার স্থিতিশীল। বাজার শান্ত ছিল।",
                            topic="Economy",
                            significance=4,
                            is_low_value=False,
                            framing_en=["The Daily Star highlighted stability."],
                            framing_bn=["দ্য ডেইলি স্টার স্থিতিশীলতার ওপর জোর দিয়েছে।"],
                        )
                    ]
                )
            ],
        )
        analyze_clusters(
            ranked,
            news_store,
            cfg,
            transport=news_transport,
            cooldown_store=composite,
            retry_delays=(),
            inter_batch_delay_s=0.0,
            now_utc=now,
        )

        # Both SQLite stores now have gemini-4-neon cooled down.
        assert news_store.is_model_in_cooldown("gemini-4-neon", now_utc=now) is True
        assert ed_store.is_model_in_cooldown("gemini-4-neon", now_utc=now) is True

        # Editorial grading immediately skips gemini-4-neon with 0 calls to it!
        ed_transport = FakeModelTransport(
            generate_responses=[
                SimpleNamespace(
                    parsed=None,
                    text=(
                        '{"items": [{"article_id": "ed_1", "bd_relevance": 90, '
                        '"global_influence": 50, "analytical_depth_score": 25, '
                        '"author_authority_score": 13, "essay_craft_score": 16, '
                        '"author_type": "editorial_board", '
                        '"analytical_mode": "institutional_editorial", '
                        '"bcs_papers": ["essay", "bd_affairs"], '
                        '"verdict": "Strong banking piece."}]}'
                    ),
                )
            ]
        )
        summary = grade_editorials_with_llm(
            ed_store,
            api_key="test-key",
            models=["gemini-4-neon", "gemini-4-hydrogen"],
            transport=ed_transport,
            cooldown_store=composite,
            retry_delays=(),
            inter_batch_delay_s=0.0,
            now_utc=now,
        )
        assert summary.graded_count == 1
        assert summary.model_used == "gemini-4-hydrogen"
        assert [m for m, _, _ in ed_transport.generate_calls] == ["gemini-4-hydrogen"]

        # Composite get_active_cooldowns keeps the later cooldown_until across stores.
        longer = now + timedelta(hours=6)
        ed_store.set_model_cooldown("gemini-4-neon", longer, "quota_daily_or_zero", now_utc=now)
        merged = composite.get_active_cooldowns(now_utc=now)
        assert merged["gemini-4-neon"] == (longer, "quota_daily_or_zero")

    # LazySqliteCooldownStore does not create missing DB files when create_on_write=False.
    missing_db = tmp_path / "never_created.db"
    lazy = LazySqliteCooldownStore(missing_db, create_on_write=False)
    assert lazy.get_active_cooldowns(now_utc=now) == {}
    assert lazy.is_model_in_cooldown("gemini-4-neon", now_utc=now) is False
    lazy.set_model_cooldown("gemini-4-neon", now + timedelta(minutes=5), "api_error", now_utc=now)
    assert not missing_db.exists()
