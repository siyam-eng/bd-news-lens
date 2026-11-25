"""Transparent 5-signal importance scoring, Blindspot detection, and topic heuristics."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from bdnews.config import RankingConfig, SourceConfig
from bdnews.models import (
    BlindspotType,
    Cluster,
    RankedCluster,
    ScoreBreakdown,
    TopicLiteral,
)

BLINDSPOT_LABELS: dict[BlindspotType, tuple[str, str]] = {
    "single_perspective": ("Single Perspective", "একক দৃষ্টিভঙ্গি"),
    "bangla_only": ("Bangla Press Only", "শুধু বাংলা সংবাদমাধ্যম"),
    "english_only": ("English Press Only", "শুধু ইংরেজি সংবাদমাধ্যম"),
}

_HIGH_IMPACT_KEYWORDS = (
    "bangladesh bank",
    "inflation",
    "policy rate",
    "budget",
    "imf",
    "election",
    "parliament",
    "supreme court",
    "high court",
    "rohingya",
    "foreign",
    "treaty",
    "reserve",
    "export",
    "বাংলাদেশ ব্যাংক",
    "মূল্যস্ফীতি",
    "বাজেট",
    "নির্বাচন",
    "সংসদ",
    "সুপ্রিম কোর্ট",
    "হাইকোর্ট",
    "রোহিঙ্গা",
    "রিজার্ভ",
)
_LOW_VALUE_KEYWORDS = (
    "horoscope",
    "viral video",
    "celebrity",
    "gossip",
    "fashion week",
    "রাশিফল",
    "ভাইরাল",
    "তারকা",
    "সেলিব্রিটি",
)

_TOPIC_KEYWORDS: list[tuple[TopicLiteral, tuple[str, ...]]] = [
    (
        "Economy",
        (
            "bank",
            "inflation",
            "gdp",
            "reserve",
            "export",
            "import",
            "tax",
            "nbr",
            "remittance",
            "budget",
            "stock",
            "taka",
            "dollar",
            "ব্যাংক",
            "মূল্যস্ফীতি",
            "রিজার্ভ",
            "রপ্তানি",
            "আমদানি",
            "রেমিট্যান্স",
            "বাজেট",
            "শেয়ারবাজার",
            "এনবিআর",
            "টাকা",
            "ডলার",
        ),
    ),
    (
        "Politics",
        (
            "election",
            "bnp",
            "awami",
            "jamaat",
            "party",
            "rally",
            "protest",
            "hartal",
            "নির্বাচন",
            "বিএনপি",
            "আওয়ামী",
            "জামায়াত",
            "সমাবেশ",
            "বিক্ষোভ",
            "রাজনীতি",
        ),
    ),
    (
        "Governance",
        (
            "ministry",
            "cabinet",
            "parliament",
            "secretary",
            "policy",
            "reform",
            "commission",
            "মন্ত্রণালয়",
            "উপদেষ্টা",
            "মন্ত্রিসভা",
            "সংসদ",
            "সংস্কার",
            "কমিশন",
        ),
    ),
    (
        "Foreign Affairs",
        (
            "india",
            "china",
            "myanmar",
            "pakistan",
            "rohingya",
            "embassy",
            "united nations",
            "diplomatic",
            "ভারত",
            "চীন",
            "মিয়ানমার",
            "পাকিস্তান",
            "রোহিঙ্গা",
            "দূতাবাস",
            "জাতিসংঘ",
            "কূটনৈতিক",
        ),
    ),
    (
        "Law & Order",
        (
            "court",
            "police",
            "rab",
            "arrest",
            "murder",
            "verdict",
            "case",
            "acc",
            "আদালত",
            "হাইকোর্ট",
            "পুলিশ",
            "র‍্যাব",
            "গ্রেপ্তার",
            "হত্যা",
            "মামলা",
            "দুদক",
        ),
    ),
    (
        "Tech & Education",
        (
            "university",
            "du",
            "buet",
            "exam",
            "hsc",
            "ssc",
            "tech",
            "ai",
            "internet",
            "btrc",
            "বিশ্ববিদ্যালয়",
            "পরীক্ষা",
            "প্রযুক্তি",
            "ইন্টারনেট",
        ),
    ),
    (
        "Sports",
        (
            "cricket",
            "bcb",
            "football",
            "match",
            "tournament",
            "goal",
            "wicket",
            "ক্রিকেট",
            "বিসিবি",
            "ফুটবল",
            "টুর্নামেন্ট",
            "ম্যাচ",
        ),
    ),
    (
        "Society",
        (
            "dengue",
            "flood",
            "hospital",
            "health",
            "metro",
            "traffic",
            "fire",
            "ডেঙ্গু",
            "বন্যা",
            "হাসপাতাল",
            "স্বাস্থ্য",
            "মেট্রোরেল",
            "যানজট",
            "আগুন",
        ),
    ),
]


def _has_burst_velocity(
    cluster: Cluster,
    now_utc: datetime,
    burst_window_hours: float,
    burst_min_sources: int,
) -> bool:
    recent_cutoff = now_utc - timedelta(hours=6)
    recent = sorted(
        (a for a in cluster.articles if a.published_at >= recent_cutoff),
        key=lambda a: a.published_at,
    )
    if len(recent) < burst_min_sources:
        return False

    window = timedelta(hours=burst_window_hours)
    for idx, anchor in enumerate(recent):
        orgs_in_window = {anchor.org_group}
        for follower in recent[idx + 1 :]:
            if follower.published_at - anchor.published_at <= window:
                orgs_in_window.add(follower.org_group)
            else:
                break
        if len(orgs_in_window) >= burst_min_sources:
            return True
    return False


def heuristic_topic(cluster: Cluster) -> TopicLiteral:
    """Assign a topic deterministically when running without Gemini."""
    combined = " ".join(f"{a.title} {a.snippet}" for a in cluster.articles).lower()
    best_topic: TopicLiteral = "Other"
    best_hits = 0
    for topic, keywords in _TOPIC_KEYWORDS:
        hits = sum(1 for kw in keywords if kw in combined)
        if hits > best_hits:
            best_hits = hits
            best_topic = topic
    return best_topic


def score_cluster(
    cluster: Cluster,
    sources_by_id: dict[str, SourceConfig],
    config: RankingConfig,
    now_utc: datetime,
    llm_significance: int | None = None,
    is_low_value: bool = False,
) -> tuple[float, ScoreBreakdown]:
    """Compute 0-100 importance score and 5-component breakdown for a cluster."""
    aware_now = (
        now_utc.astimezone(UTC) if now_utc.tzinfo is not None else now_utc.replace(tzinfo=UTC)
    )
    weights = config.weights

    # 1. Outlet Breadth (35% default), deduplicated by org_group
    org_weights: dict[str, float] = {}
    perspectives: set[str] = set()
    langs: set[str] = set()
    for art in cluster.articles:
        src = sources_by_id.get(art.source_id)
        w = src.weight if src is not None else 1.0
        org_weights[art.org_group] = max(org_weights.get(art.org_group, 0.0), w)
        if src is not None:
            perspectives.add(src.perspective)
        langs.add(art.language)

    weighted_org_sum = sum(org_weights.values())
    breadth_norm = min(1.0, math.log1p(weighted_org_sum) / math.log1p(8.0))
    breadth_score = round(100.0 * weights.breadth * breadth_norm, 1)

    # 2. Perspective & Bilingual Spread (20% default: 12pt perspective + 8pt bilingual)
    persp_norm = min(1.0, max(0, len(perspectives) - 1) / 3.0)
    bilingual_bonus = 1.0 if {"bn", "en"}.issubset(langs) else 0.0
    diversity_norm = 0.6 * persp_norm + 0.4 * bilingual_bonus
    diversity_score = round(100.0 * weights.diversity * diversity_norm, 1)

    # 3. Front-Page Prominence (20% default)
    ranks = [a.homepage_rank for a in cluster.articles if a.homepage_rank is not None]
    if not ranks:
        prominence_score = 0.0
    else:
        best_rank = min(ranks)
        lead_orgs = len(
            {
                a.org_group
                for a in cluster.articles
                if a.homepage_rank is not None and a.homepage_rank <= 5
            }
        )
        rank_term = 0.6 * max(0.0, min(1.0, (16 - best_rank) / 15.0))
        lead_term = 0.4 * min(1.0, lead_orgs / 4.0)
        prominence_score = round(100.0 * weights.prominence * min(1.0, rank_term + lead_term), 1)

    # 4. Recency & Burst Velocity (15% default: 11pt decay + 4pt burst)
    latest_pub = max(a.published_at for a in cluster.articles)
    age_hours = max(0.0, (aware_now - latest_pub).total_seconds() / 3600.0)
    decay_fraction = 0.5 ** (age_hours / config.recency_half_life_hours)
    is_burst = _has_burst_velocity(
        cluster,
        aware_now,
        config.burst_window_hours,
        config.burst_min_sources,
    )
    recency_norm = (11.0 / 15.0) * decay_fraction + (4.0 / 15.0 if is_burst else 0.0)
    recency_score = round(100.0 * weights.recency * min(1.0, recency_norm), 1)

    # 5. Impact & Quality (10% default)
    if llm_significance is not None:
        impact_norm = max(0.0, min(1.0, (llm_significance - 1) / 4.0))
    else:
        combined = " ".join(f"{a.title} {a.snippet}" for a in cluster.articles).lower()
        impact_norm = 0.5
        if any(kw in combined for kw in _HIGH_IMPACT_KEYWORDS):
            impact_norm += 0.2
        if any(kw in combined for kw in _LOW_VALUE_KEYWORDS):
            impact_norm -= 0.2
        impact_norm = max(0.0, min(1.0, impact_norm))
    impact_score = round(100.0 * weights.impact * impact_norm, 1)

    breakdown = ScoreBreakdown(
        breadth=breadth_score,
        diversity=diversity_score,
        prominence=prominence_score,
        recency=recency_score,
        impact=impact_score,
    )
    total = breadth_score + diversity_score + prominence_score + recency_score + impact_score
    if is_low_value:
        total *= config.low_value_multiplier
    total = round(max(0.0, min(100.0, total)), 1)

    return (total, breakdown)


def detect_blindspot(
    cluster: Cluster,
    sources_by_id: dict[str, SourceConfig],
) -> tuple[bool, BlindspotType | None, str | None, str | None]:
    """Deterministically detect Single Perspective, Bangla-Only, or English-Only Blindspots."""
    article_count = len(cluster.articles)
    ranks = [a.homepage_rank for a in cluster.articles if a.homepage_rank is not None]
    best_rank = min(ranks) if ranks else None

    if article_count < 2 and (best_rank is None or best_rank > 3):
        return (False, None, None, None)

    org_perspective_map: dict[str, str] = {}
    bn_count = 0
    en_count = 0
    for art in cluster.articles:
        if art.language == "bn":
            bn_count += 1
        else:
            en_count += 1
        src = sources_by_id.get(art.source_id)
        if src is not None and art.org_group not in org_perspective_map:
            org_perspective_map[art.org_group] = src.perspective

    unique_orgs = len(org_perspective_map) if org_perspective_map else len(
        {a.org_group for a in cluster.articles}
    )

    if unique_orgs >= 2 and org_perspective_map:
        counts: dict[str, int] = {}
        for persp in org_perspective_map.values():
            counts[persp] = counts.get(persp, 0) + 1
        max_persp_count = max(counts.values())
        if max_persp_count / unique_orgs >= 0.80:
            label_en, label_bn = BLINDSPOT_LABELS["single_perspective"]
            return (True, "single_perspective", label_en, label_bn)

    if unique_orgs >= 3 and bn_count >= 3 and en_count == 0:
        label_en, label_bn = BLINDSPOT_LABELS["bangla_only"]
        return (True, "bangla_only", label_en, label_bn)

    if (unique_orgs >= 2 or (best_rank is not None and best_rank <= 3)) and (
        en_count >= 2 and bn_count == 0
    ):
        label_en, label_bn = BLINDSPOT_LABELS["english_only"]
        return (True, "english_only", label_en, label_bn)

    return (False, None, None, None)


def rank_clusters(
    clusters: list[Cluster],
    sources_by_id: dict[str, SourceConfig],
    config: RankingConfig,
    now_utc: datetime,
    llm_metrics: dict[str, tuple[int, bool]] | None = None,
) -> list[RankedCluster]:
    """Score, detect Blindspots, and sort clusters descending by importance."""
    ranked: list[RankedCluster] = []
    metrics = llm_metrics or {}

    for cluster in clusters:
        sig, low_val = metrics.get(cluster.cluster_id, (None, False))
        score, breakdown = score_cluster(
            cluster,
            sources_by_id=sources_by_id,
            config=config,
            now_utc=now_utc,
            llm_significance=sig,
            is_low_value=low_val,
        )
        is_bs, bs_type, bs_en, bs_bn = detect_blindspot(cluster, sources_by_id)
        ranked.append(
            RankedCluster(
                cluster=cluster,
                importance_score=score,
                score_breakdown=breakdown,
                is_blindspot=is_bs,
                blindspot_type=bs_type,
                blindspot_label_en=bs_en,
                blindspot_label_bn=bs_bn,
            )
        )

    ranked.sort(
        key=lambda rc: (
            -rc.importance_score,
            -max(a.published_at.timestamp() for a in rc.cluster.articles),
            rc.cluster.cluster_id,
        )
    )
    return ranked
