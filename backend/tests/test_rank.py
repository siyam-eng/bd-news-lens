"""Tests for 5-signal importance ranking, org_group deduplication, and Blindspots."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from bdnews.config import RankingConfig, SourceConfig
from bdnews.models import Cluster, NormalizedArticle
from bdnews.pipeline.rank import detect_blindspot, rank_clusters, score_cluster


def _sources() -> dict[str, SourceConfig]:
    specs = [
        ("prothom_alo", "prothom_alo", "bn", "mainstream_liberal", 1.3),
        ("daily_star", "daily_star", "en", "mainstream_liberal", 1.3),
        ("tbs_news", "tbs_news", "en", "business_economic", 1.2),
        ("bonik_barta", "bonik_barta", "bn", "business_economic", 1.1),
        ("bdnews24_bn", "bdnews24", "bn", "mainstream_liberal", 1.1),
        ("bdnews24_en", "bdnews24", "en", "mainstream_liberal", 1.1),
        ("naya_diganta", "naya_diganta", "bn", "conservative_right", 1.0),
        ("samakal", "samakal", "bn", "corporate_mainstream", 1.1),
        ("jugantor", "jugantor", "bn", "corporate_mainstream", 1.1),
    ]
    return {
        sid: SourceConfig(
            id=sid,
            name=sid,
            name_bn=sid,
            org_group=org,
            language=lang,  # type: ignore[arg-type]
            category="online_portal",
            perspective=persp,
            weight=w,
            homepage_url=f"https://{sid}.example.com/",
        )
        for sid, org, lang, persp, w in specs
    }


def _art(
    aid: str,
    src_id: str,
    org_group: str,
    lang: str,
    published_at: datetime,
    homepage_rank: int | None = None,
) -> NormalizedArticle:
    return NormalizedArticle(
        id=aid,
        source_id=src_id,
        org_group=org_group,
        language=lang,  # type: ignore[arg-type]
        url=f"https://example.com/{aid}",
        title="Headline",
        homepage_rank=homepage_rank,
        published_at=published_at,
        fetched_at=published_at,
    )


def test_score_components_org_group_dedup_burst_and_low_value_demotion() -> None:
    now = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
    sources = _sources()
    cfg = RankingConfig()

    # Bilingual bdnews24 (1 org_group) vs distinct orgs + front page + burst within 2h
    c_major = Cluster(
        cluster_id="c_major",
        articles=[
            _art("a1", "prothom_alo", "prothom_alo", "bn", now - timedelta(minutes=20), 1),
            _art("a2", "daily_star", "daily_star", "en", now - timedelta(minutes=30), 2),
            _art("a3", "tbs_news", "tbs_news", "en", now - timedelta(minutes=40), 3),
            _art("a4", "naya_diganta", "naya_diganta", "bn", now - timedelta(minutes=50), 4),
            _art("a5", "bdnews24_bn", "bdnews24", "bn", now - timedelta(minutes=55), None),
            _art("a6", "bdnews24_en", "bdnews24", "en", now - timedelta(minutes=58), None),
        ],
    )
    c_minor = Cluster(
        cluster_id="c_minor",
        articles=[_art("m1", "naya_diganta", "naya_diganta", "bn", now - timedelta(hours=18))],
    )

    score_major, bd_major = score_cluster(c_major, sources, cfg, now, llm_significance=5)
    score_minor, _ = score_cluster(c_minor, sources, cfg, now, llm_significance=2)

    assert score_major > score_minor
    assert bd_major.prominence == pytest.approx(20.0)
    assert bd_major.diversity == pytest.approx(16.0)  # 3 perspectives (8pt) + bilingual (8pt)
    assert bd_major.recency > 14.0  # burst bonus (+4.0) included
    assert bd_major.impact == pytest.approx(10.0)

    # Low value demotion applies 0.55x multiplier
    score_fluff, _ = score_cluster(
        c_major, sources, cfg, now, llm_significance=5, is_low_value=True
    )
    assert score_fluff == pytest.approx(round(score_major * 0.55, 1))

    # Check org_group deduplication on bdnews24_bn + bdnews24_en alone vs 1 edition
    c_both = Cluster(
        cluster_id="c_both",
        articles=[
            _art("b1", "bdnews24_bn", "bdnews24", "bn", now),
            _art("b2", "bdnews24_en", "bdnews24", "en", now),
        ],
    )
    c_one = Cluster(
        cluster_id="c_one",
        articles=[_art("b1", "bdnews24_bn", "bdnews24", "bn", now)],
    )
    _, bd_both = score_cluster(c_both, sources, cfg, now)
    _, bd_one = score_cluster(c_one, sources, cfg, now)
    assert bd_both.breadth == bd_one.breadth
    assert bd_both.diversity > bd_one.diversity


def test_blindspot_detection_rules_and_priority_order() -> None:
    now = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
    sources = _sources()

    # Single perspective (100% business_economic across bn + en)
    c_single_persp = Cluster(
        cluster_id="c1",
        articles=[
            _art("1", "tbs_news", "tbs_news", "en", now),
            _art("2", "bonik_barta", "bonik_barta", "bn", now),
        ],
    )
    is_bs, btype, lbl_en, lbl_bn = detect_blindspot(c_single_persp, sources)
    assert (is_bs, btype, lbl_en) == (True, "single_perspective", "Single Perspective")
    assert lbl_bn == "একক দৃষ্টিভঙ্গি"

    # Bangla-only (>= 3 diverse-perspective Bangla orgs, 0 English)
    c_bn_only = Cluster(
        cluster_id="c2",
        articles=[
            _art("1", "prothom_alo", "prothom_alo", "bn", now),
            _art("2", "samakal", "samakal", "bn", now),
            _art("3", "naya_diganta", "naya_diganta", "bn", now),
        ],
    )
    assert detect_blindspot(c_bn_only, sources)[:2] == (True, "bangla_only")

    # English-only (>= 2 diverse-perspective English orgs, 0 Bangla)
    c_en_only = Cluster(
        cluster_id="c3",
        articles=[
            _art("1", "daily_star", "daily_star", "en", now),
            _art("2", "tbs_news", "tbs_news", "en", now),
        ],
    )
    assert detect_blindspot(c_en_only, sources)[:2] == (True, "english_only")

    # Ranking integrates blindspots cleanly
    ranked = rank_clusters([c_en_only, c_single_persp], sources, RankingConfig(), now)
    assert len(ranked) == 2
    assert all(r.is_blindspot for r in ranked)
