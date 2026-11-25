"""Batched Gemini framing analysis with SQLite cluster-hash caching and 3-tier fallback."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from google.genai import types
from pydantic import BaseModel

from bdnews.config import AppConfig, SourceConfig
from bdnews.models import (
    Cluster,
    ClusterAnalysisItem,
    LLMMode,
    RankedCluster,
    TopicLiteral,
)
from bdnews.pipeline.genai_client import create_genai_client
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


class BatchAnalysisResponse(BaseModel):
    """Structured batch wrapper returned by Gemini generate_content."""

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


def _is_quota_or_rate_limit(exc: Exception) -> bool:
    for attr in ("code", "status_code"):
        val = getattr(exc, attr, None)
        if val == 429:
            return True
    msg = str(exc).lower()
    return any(
        marker in msg
        for marker in ("429", "resource_exhausted", "rate limit", "quota exceeded")
    )


def _call_batch_with_retries(
    client: Any,
    model: str,
    batch: Sequence[RankedCluster],
    sources_by_id: dict[str, SourceConfig],
    retry_delays: tuple[float, ...],
) -> list[ClusterAnalysisItem]:
    prompt = _build_batch_prompt(batch, sources_by_id)
    config = types.GenerateContentConfig(
        system_instruction=_SYSTEM_INSTRUCTION,
        temperature=0.2,
        response_mime_type="application/json",
        response_schema=BatchAnalysisResponse,
    )

    last_exc: Exception | None = None
    for attempt in range(len(retry_delays) + 1):
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
            parsed = getattr(response, "parsed", None)
            if isinstance(parsed, BatchAnalysisResponse):
                return parsed.items
            if isinstance(parsed, dict):
                return BatchAnalysisResponse.model_validate(parsed).items
            text = getattr(response, "text", None)
            if not text:
                raise ValueError(f"Empty response from Gemini model {model}")
            return BatchAnalysisResponse.model_validate_json(text).items
        except Exception as exc:
            last_exc = exc
            if _is_quota_or_rate_limit(exc) or attempt >= len(retry_delays):
                raise
            delay = retry_delays[attempt]
            if delay > 0:
                time.sleep(delay)

    assert last_exc is not None
    raise last_exc


def _run_model_pass(
    remaining: Sequence[RankedCluster],
    model: str,
    store: NewsStore,
    config: AppConfig,
    client: Any,
    retry_delays: tuple[float, ...],
    inter_batch_delay_s: float = 1.0,
) -> tuple[dict[str, ClusterAnalysisItem], int, int, bool]:
    """Attempt cache lookup + batched Gemini calls for a single model.

    Returns (results_by_cluster_id, api_calls, cache_hits, failed).
    """
    results: dict[str, ClusterAnalysisItem] = {}
    uncached: list[RankedCluster] = []
    cache_hits = 0

    for rc in remaining:
        cached = store.get_cluster_analysis(model, rc.cluster.cluster_hash)
        if cached is not None:
            # Ensure cluster_id matches current cluster even if identical articles got reloaded.
            results[rc.cluster.cluster_id] = cached.model_copy(
                update={"cluster_id": rc.cluster.cluster_id}
            )
            cache_hits += 1
        else:
            uncached.append(rc)

    api_calls = 0
    failed = False
    batch_size = config.llm.batch_size
    sources_by_id = config.sources_by_id
    batch_starts = list(range(0, len(uncached), batch_size))

    for idx, start in enumerate(batch_starts):
        if idx > 0 and inter_batch_delay_s > 0:
            time.sleep(inter_batch_delay_s)
        batch = uncached[start : start + batch_size]
        try:
            items = _call_batch_with_retries(client, model, batch, sources_by_id, retry_delays)
            api_calls += 1
        except Exception:
            failed = True
            break

        items_by_id = {item.cluster_id: item for item in items}
        for rc in batch:
            item = items_by_id.get(rc.cluster.cluster_id)
            if item is not None:
                store.save_cluster_analysis(model, rc.cluster.cluster_hash, item)
                results[rc.cluster.cluster_id] = item

    return (results, api_calls, cache_hits, failed)


def analyze_clusters(
    ranked: list[RankedCluster],
    store: NewsStore,
    config: AppConfig,
    client: Any | None = None,
    no_llm: bool = False,
    retry_delays: tuple[float, ...] = (2.0, 5.0),
    inter_batch_delay_s: float = 1.0,
) -> AnalysisResult:
    """Analyze selected clusters via primary -> fallback -> --no-llm degradation chain."""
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
        client is not None or bool(config.llm.api_key)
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

    active_client = client or create_genai_client(config)
    primary_model = config.llm.primary_model
    fallback_model = config.llm.fallback_model

    # Tier 1: Primary model (gemini-4-neon)
    tier1_results, api_calls, cache_hits, tier1_failed = _run_model_pass(
        selected,
        primary_model,
        store,
        config,
        active_client,
        retry_delays,
        inter_batch_delay_s=inter_batch_delay_s,
    )
    analyses: dict[str, ClusterAnalysisItem] = dict(tier1_results)

    if not tier1_failed:
        return AnalysisResult(
            analyses_by_cluster=analyses,
            llm_mode="full",
            analysis_model_used=primary_model,
            api_calls_made=api_calls,
            cache_hits=cache_hits,
            stories_analyzed=len(analyses),
        )

    # Tier 2: Fallback model (gemini-4-hydrogen) for remaining clusters
    remaining = [rc for rc in selected if rc.cluster.cluster_id not in analyses]
    tier2_results, t2_calls, t2_hits, tier2_failed = _run_model_pass(
        remaining,
        fallback_model,
        store,
        config,
        active_client,
        retry_delays,
        inter_batch_delay_s=inter_batch_delay_s,
    )
    analyses.update(tier2_results)
    api_calls += t2_calls
    cache_hits += t2_hits

    if not tier2_failed:
        return AnalysisResult(
            analyses_by_cluster=analyses,
            llm_mode="fallback_model",
            analysis_model_used=fallback_model,
            api_calls_made=api_calls,
            cache_hits=cache_hits,
            stories_analyzed=len(analyses),
        )

    # Tier 3: Degraded --no-llm mode (preserving any cached/succeeded analyses)
    return AnalysisResult(
        analyses_by_cluster=analyses,
        llm_mode="no_llm",
        analysis_model_used=None,
        api_calls_made=api_calls,
        cache_hits=cache_hits,
        stories_analyzed=len(analyses),
    )
