"""Tests for Gemini embedding clustering, anti-chaining, and offline fallback clustering."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from google.genai import types

from bdnews.config import AppConfig, LLMConfig, PerspectiveMeta, SourceConfig
from bdnews.models import NormalizedArticle
from bdnews.pipeline.cluster import cluster_articles
from bdnews.storage import NewsStore


def _make_cfg(api_key: str | None = None) -> AppConfig:
    return AppConfig(
        llm=LLMConfig(api_key=api_key),
        perspectives={
            "mainstream_liberal": PerspectiveMeta(
                label_en="Mainstream", label_bn="মূলধারা", color="#2563eb"
            )
        },
        sources=[
            SourceConfig(
                id="prothom_alo",
                name="Prothom Alo",
                name_bn="প্রথম আলো",
                language="bn",
                category="bangla_daily",
                perspective="mainstream_liberal",
                homepage_url="https://www.prothomalo.com/",
            ),
            SourceConfig(
                id="daily_star",
                name="The Daily Star",
                name_bn="দ্য ডেইলি স্টার",
                language="en",
                category="english_daily",
                perspective="mainstream_liberal",
                homepage_url="https://www.thedailystar.net/",
            ),
        ],
    )


def _art(
    aid: str,
    source_id: str,
    lang: str,
    title: str,
    published_at: datetime,
    snippet: str = "",
) -> NormalizedArticle:
    return NormalizedArticle(
        id=aid,
        source_id=source_id,
        org_group=source_id,
        language=lang,  # type: ignore[arg-type]
        url=f"https://example.com/{aid}",
        title=title,
        snippet=snippet,
        published_at=published_at,
        fetched_at=published_at,
    )


class _FakeEmbedModels:
    def __init__(self, vec_map: dict[str, list[float]]) -> None:
        self._vec_map = vec_map
        self.calls = 0

    def embed_content(
        self, *, model: str, contents: list[types.Content], config: object
    ) -> object:
        self.calls += 1
        items = []
        for entry in contents:
            assert isinstance(entry, types.Content)
            text = (entry.parts[0].text or "") if entry.parts else ""
            matched = [0.0, 0.0, 0.0, 1.0]
            for prefix, vec in self._vec_map.items():
                if prefix in text:
                    matched = vec
                    break
            items.append(SimpleNamespace(values=matched))
        return SimpleNamespace(embeddings=items)


def test_embedding_clustering_merges_bilingual_caches_and_prevents_chaining(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    cfg = _make_cfg(api_key="test-key")

    a_bn = _art("bn1", "prothom_alo", "bn", "নীতি সুদহার বাড়াল বাংলাদেশ ব্যাংক", now)
    a_en = _art("en1", "daily_star", "en", "Bangladesh Bank raises policy rate", now)
    a_old = _art(
        "old1",
        "daily_star",
        "en",
        "Old policy rate story from days ago",
        now - timedelta(hours=60),
    )
    a_bridge = _art("br1", "daily_star", "en", "Unrelated banking bridge item", now)

    fake_models = _FakeEmbedModels(
        {
            "নীতি সুদহার": [1.0, 0.0, 0.0, 0.0],
            "Bangladesh Bank raises": [0.99, 0.14, 0.0, 0.0],
            "Old policy rate": [0.99, 0.10, 0.0, 0.0],
            # Similarity to en1 (~0.75) vs bn1 (~0.64) tests outlier peel-off
            "Unrelated banking": [0.64, 0.76, 0.0, 0.0],
        }
    )
    fake_client = SimpleNamespace(models=fake_models)

    with NewsStore(tmp_path / "news.db") as store:
        store.upsert_articles([a_bn, a_en, a_old, a_bridge])
        clusters, used_model = cluster_articles(
            [a_bn, a_en, a_old, a_bridge], store, cfg, client=fake_client
        )

        assert used_model == "gemini-embedding-2"
        assert fake_models.calls == 1

        # Second call uses SQLite cached vectors with zero API calls
        clusters2, _ = cluster_articles(
            [a_bn, a_en, a_old, a_bridge], store, cfg, client=fake_client
        )
        assert fake_models.calls == 1
        assert clusters == clusters2

    by_size = sorted(clusters, key=lambda c: len(c.articles), reverse=True)
    assert [a.id for a in by_size[0].articles] == ["bn1", "en1"] or set(
        a.id for a in by_size[0].articles
    ) == {"bn1", "en1"}
    # old1 split by 48h span; br1 peeled off by 0.68 min intra-cluster similarity
    singleton_ids = {c.articles[0].id for c in by_size[1:]}
    assert singleton_ids == {"old1", "br1"}


def test_offline_no_llm_clusters_same_and_cross_lingual_glossary(tmp_path: Path) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    cfg = _make_cfg(api_key=None)

    bn1 = _art(
        "bn1",
        "prothom_alo",
        "bn",
        "মূল্যস্ফীতি কমাতে বাংলাদেশ ব্যাংকের নীতি সুদহার ৫০ বেসিস পয়েন্ট বৃদ্ধি",
        now,
    )
    bn2 = _art(
        "bn2",
        "prothom_alo",
        "bn",
        "মূল্যস্ফীতি নিয়ন্ত্রণে নীতি সুদহার ৫০ বেসিস পয়েন্ট বাড়াল বাংলাদেশ ব্যাংক",
        now - timedelta(minutes=30),
    )
    en1 = _art(
        "en1",
        "daily_star",
        "en",
        "Bangladesh Bank hikes policy rate by 50 bps to curb inflation",
        now - timedelta(minutes=20),
    )
    other = _art(
        "en2",
        "daily_star",
        "en",
        "Tigers announce 15-member cricket squad for Sylhet test",
        now,
    )

    with NewsStore(tmp_path / "news.db") as store:
        store.upsert_articles([bn1, bn2, en1, other])
        clusters, used_model = cluster_articles(
            [bn1, bn2, en1, other], store, cfg, no_llm=True
        )

    assert used_model is None
    assert len(clusters) == 2
    sizes = sorted(len(c.articles) for c in clusters)
    assert sizes == [1, 3]


def test_embedding_cascade_falls_back_to_embedding_001_and_sets_cooldown(tmp_path: Path) -> None:
    now = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)
    cfg = _make_cfg(api_key="test-key").model_copy(
        update={
            "llm": _make_cfg(api_key="test-key").llm.model_copy(
                update={"embedding_models": ["gemini-embedding-2", "gemini-embedding-001"]}
            )
        }
    )

    a1 = _art("a1", "prothom_alo", "bn", "নীতি সুদহার বৃদ্ধি", now)
    a2 = _art("a2", "daily_star", "en", "Policy rate hike", now)

    class _QuotaError(Exception):
        code = 429

    class _CascadeEmbedModels:
        def __init__(self) -> None:
            self.models_called: list[str] = []

        def embed_content(
            self, *, model: str, contents: list[types.Content], config: object
        ) -> object:
            self.models_called.append(model)
            if model == "gemini-embedding-2":
                raise _QuotaError("429 RESOURCE_EXHAUSTED quota exceeded")
            return SimpleNamespace(
                embeddings=[SimpleNamespace(values=[1.0, 0.0, 0.0]) for _ in contents]
            )

    fake_models = _CascadeEmbedModels()
    with NewsStore(tmp_path / "news.db") as store:
        store.upsert_articles([a1, a2])
        clusters, used_model = cluster_articles(
            [a1, a2],
            store,
            cfg,
            client=SimpleNamespace(models=fake_models),
            now_utc=now,
            inter_batch_delay_s=0.0,
        )

        assert used_model == "gemini-embedding-001"
        assert fake_models.models_called == ["gemini-embedding-2", "gemini-embedding-001"]
        assert len(clusters) == 1
        assert store.is_model_in_cooldown("gemini-embedding-2", now_utc=now) is True
        assert store.is_model_in_cooldown("gemini-embedding-001", now_utc=now) is False
