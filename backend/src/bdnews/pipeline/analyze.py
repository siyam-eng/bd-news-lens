"""Batched Gemini/Gemma framing analysis with SQLite caching and multi-model cascade."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from bdnews.config import AppConfig, SourceConfig
from bdnews.models import (
    Cluster,
    ClusterAnalysisItem,
    LLMMode,
    RankedCluster,
    TopicLiteral,
)
from bdnews.pipeline.genai_client import (
    CooldownStore,
    ModelTransport,
    coerce_model_transport,
    run_structured_batch_cascade,
)
from bdnews.pipeline.rank import heuristic_topic
from bdnews.storage import NewsStore

_SYSTEM_INSTRUCTION = """You are a senior bilingual news editor analyzing Bangladeshi online media.
Rules:
1. Ground every fact strictly in the provided headlines and snippets. Never invent numbers,
   quotes, or background events.
2. Summarize neutrally in 2 concise sentences in both English (summary_en) and natural
   journalistic Bangladeshi Bangla (summary_bn).
3. Produce concise neutral headlines (<= 14 words) in English (headline_en) and Bangla
   (headline_bn).
4. In framing_en and framing_bn (2-3 concrete bullets each), cite specific outlet names
   present in the cluster and explain observable angle or headline differences (e.g.,
   economic cost vs. consumer relief, official statement vs. critical scrutiny).
5. If all outlets in the cluster carry virtually identical wire/press-release copy, state
   clearly that outlets carried uniform wire/statement framing instead of inventing differences.
6. Return one structured item per input cluster_id with exact matching cluster_id."""

_PLAIN_JSON_GUIDE = (
    "Return ONLY valid raw JSON (no markdown fences) matching this exact structure:\n"
    '{"items": [{"cluster_id": "...", "headline_en": "...", "headline_bn": "...", '
    '"summary_en": "...", "summary_bn": "...", '
    '"topic": "Politics|Governance|Economy|Foreign Affairs|Law & Order|Society|'
    'Tech & Education|Sports|Other", '
    '"significance": 1, "is_low_value": false, '
    '"framing_en": ["..."], "framing_bn": ["..."]}]}'
)

class BatchAnalysisResponse(BaseModel):
    """Structured batch wrapper returned by Gemini/Gemma generate_content."""

    items: list[ClusterAnalysisItem]


@dataclass
class AnalysisResult:
    """Outputs and quota telemetry from cluster analysis."""

    analyses_by_cluster: dict[str, ClusterAnalysisItem]
    llm_mode: LLMMode
    analysis_model_used: str | None
    api_calls_made: int
    cache_hits: int
    stories_analyzed: int


def select_clusters_for_analysis(
    ranked: list[RankedCluster],
    max_top: int = 25,
    max_blindspots: int = 5,
) -> list[RankedCluster]:
    """Select top ranked clusters plus top non-top blindspots up to max_blindspots."""
    selected = list(ranked[:max_top])
    if max_blindspots <= 0 or len(ranked) <= max_top:
        return selected

    extra = [rc for rc in ranked[max_top:] if rc.is_blindspot][:max_blindspots]
    selected.extend(extra)
    return selected


def fallback_native_fields(
    cluster: Cluster,
    sources_by_id: dict[str, SourceConfig],
) -> tuple[str | None, str | None, TopicLiteral]:
    """Select highest-weight native English/Bangla titles and heuristic topic."""

    def _best_title(lang: str) -> str | None:
        candidates = [a for a in cluster.articles if a.language == lang]
        if not candidates:
            return None
        best = max(
            candidates,
            key=lambda a: (
                sources_by_id[a.source_id].weight if a.source_id in sources_by_id else 1.0,
                -(a.homepage_rank if a.homepage_rank is not None else 999),
                a.published_at.timestamp(),
            ),
        )
        return best.title

    return (_best_title("en"), _best_title("bn"), heuristic_topic(cluster))


def _build_batch_prompt(
    batch: Sequence[RankedCluster],
    sources_by_id: dict[str, SourceConfig],
) -> str:
    blocks: list[str] = []
    for rc in batch:
        lines = [f"=== CLUSTER {rc.cluster.cluster_id} ==="]
        for art in rc.cluster.articles[:10]:
            src = sources_by_id.get(art.source_id)
            src_name = src.name if src else art.source_id
            persp = src.perspective if src else "unknown"
            rank_txt = f", front_page=#{art.homepage_rank}" if art.homepage_rank else ""
            snippet_txt = f" | Snippet: {art.snippet[:260]}" if art.snippet else ""
            lines.append(
                f"- [{art.language.upper()}] {src_name} (perspective={persp}{rank_txt}): "
                f"{art.title}{snippet_txt}"
            )
        blocks.append("\n".join(lines))

    return (
        "Analyze each news cluster below and return JSON matching the schema.\n\n"
        + "\n\n".join(blocks)
    )


def analyze_clusters(
    ranked: list[RankedCluster],
    store: NewsStore,
    config: AppConfig,
    client: Any | None = None,
    no_llm: bool = False,
    retry_delays: tuple[float, ...] = (2.0, 5.0),
    inter_batch_delay_s: float = 1.0,
    now_utc: datetime | None = None,
    *,
    transport: ModelTransport | None = None,
    cooldown_store: CooldownStore | None = None,
) -> AnalysisResult:
    """Analyze selected clusters via SQLite cache + multi-model cascade -> --no-llm."""
    selected = select_clusters_for_analysis(
        ranked,
        max_top=config.llm.max_clusters_to_analyze,
        max_blindspots=config.llm.max_blindspots_to_analyze,
    )
    if not selected:
        return AnalysisResult(
            analyses_by_cluster={},
            llm_mode="no_llm",
            analysis_model_used=None,
            api_calls_made=0,
            cache_hits=0,
            stories_analyzed=0,
        )

    use_llm = not no_llm and not config.llm.no_llm and (
        transport is not None or client is not None or bool(config.llm.api_key)
    )
    if not use_llm:
        return AnalysisResult(
            analyses_by_cluster={},
            llm_mode="no_llm",
            analysis_model_used=None,
            api_calls_made=0,
            cache_hits=0,
            stories_analyzed=0,
        )

    check_now = now_utc or datetime.now(UTC)
    model_cascade = config.llm.analysis_models
    analyses: dict[str, ClusterAnalysisItem] = {}
    remaining: list[RankedCluster] = []
    models_contributing: set[str] = set()
    cache_hits = 0

    for rc in selected:
        cached = store.get_best_cluster_analysis(rc.cluster.cluster_hash, model_cascade)
        if cached is not None:
            cached_model, item = cached
            analyses[rc.cluster.cluster_id] = item.model_copy(
                update={"cluster_id": rc.cluster.cluster_id}
            )
            models_contributing.add(cached_model)
            cache_hits += 1
        else:
            remaining.append(rc)

    active_transport = coerce_model_transport(transport, client=client, config=config)
    active_cooldowns = cooldown_store or store

    def _on_match(rc: RankedCluster, item: ClusterAnalysisItem, model: str) -> None:
        store.save_cluster_analysis(model, rc.cluster.cluster_hash, item, now_utc=check_now)
        analyses[rc.cluster.cluster_id] = item
        models_contributing.add(model)

    cascade_res = run_structured_batch_cascade(
        remaining,
        models=model_cascade,
        transport=active_transport,
        cooldown_store=active_cooldowns,
        system_instruction=_SYSTEM_INSTRUCTION,
        plain_json_guide=_PLAIN_JSON_GUIDE,
        response_schema=BatchAnalysisResponse,
        prompt_builder=lambda batch: _build_batch_prompt(batch, config.sources_by_id),
        item_id=lambda rc: rc.cluster.cluster_id,
        response_item_id=lambda item: item.cluster_id,
        on_match=_on_match,
        batch_size=config.llm.batch_size,
        retry_delays=retry_delays,
        inter_batch_delay_s=inter_batch_delay_s,
        now_utc=check_now,
    )
    api_calls = cascade_res.api_calls_made

    ordered_models = [m for m in model_cascade if m in models_contributing] + sorted(
        models_contributing - set(model_cascade)
    )
    used_models_str = ", ".join(ordered_models) if ordered_models else None

    if not analyses:
        llm_mode: LLMMode = "no_llm"
        used_models_str = None
    elif len(analyses) == len(selected) and models_contributing == {model_cascade[0]}:
        llm_mode = "full"
    else:
        llm_mode = "fallback_model"

    return AnalysisResult(
        analyses_by_cluster=analyses,
        llm_mode=llm_mode,
        analysis_model_used=used_models_str,
        api_calls_made=api_calls,
        cache_hits=cache_hits,
        stories_analyzed=len(analyses),
    )
