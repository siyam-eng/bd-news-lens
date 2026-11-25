"""Batched Gemini/Gemma framing analysis with SQLite caching and multi-model cascade."""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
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
from bdnews.pipeline.genai_client import classify_error_cooldown, create_genai_client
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

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.DOTALL)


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


def _is_fast_fail_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code in {404, 429, 503, 504}:
        return True
    msg = str(exc).lower()
    return any(
        marker in msg
        for marker in (
            "429",
            "resource_exhausted",
            "rate limit",
            "quota",
            "503",
            "unavailable",
            "504",
            "deadline_exceeded",
            "404",
            "not_found",
            "is no longer available",
        )
    )


def _is_unsupported_structured_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    msg = str(exc).lower()
    is_400 = code == 400 or "400" in msg or "invalid_argument" in msg
    return is_400 and any(
        kw in msg
        for kw in (
            "system",
            "developer instruction",
            "response_mime_type",
            "response_schema",
            "json mode",
            "structured",
        )
    )


def _extract_json_text(raw: str) -> str:
    cleaned = _FENCE_RE.sub("", raw.strip()).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _parse_response(response: Any, model: str) -> list[ClusterAnalysisItem]:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, BatchAnalysisResponse):
        return parsed.items
    if isinstance(parsed, dict):
        return BatchAnalysisResponse.model_validate(parsed).items
    text = getattr(response, "text", None)
    if not text:
        raise ValueError(f"Empty response from model {model}")
    return BatchAnalysisResponse.model_validate_json(_extract_json_text(text)).items


def _call_batch_with_retries(
    client: Any,
    model: str,
    batch: Sequence[RankedCluster],
    sources_by_id: dict[str, SourceConfig],
    retry_delays: tuple[float, ...],
) -> list[ClusterAnalysisItem]:
    prompt = _build_batch_prompt(batch, sources_by_id)
    structured_cfg = types.GenerateContentConfig(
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
                config=structured_cfg,
            )
            return _parse_response(response, model)
        except Exception as exc:
            last_exc = exc
            if _is_unsupported_structured_error(exc):
                plain_prompt = f"{_SYSTEM_INSTRUCTION}\n\n{_PLAIN_JSON_GUIDE}\n\n{prompt}"
                plain_cfg = types.GenerateContentConfig(temperature=0.2)
                plain_resp = client.models.generate_content(
                    model=model,
                    contents=plain_prompt,
                    config=plain_cfg,
                )
                return _parse_response(plain_resp, model)

            if _is_fast_fail_error(exc) or attempt >= len(retry_delays):
                raise
            delay = retry_delays[attempt]
            if delay > 0:
                time.sleep(delay)

    assert last_exc is not None
    raise last_exc


def _run_single_model_on_remaining(
    remaining: list[RankedCluster],
    model: str,
    store: NewsStore,
    config: AppConfig,
    client: Any,
    retry_delays: tuple[float, ...],
    inter_batch_delay_s: float,
    now_utc: datetime,
) -> tuple[dict[str, ClusterAnalysisItem], list[RankedCluster], int]:
    """Run one model across as many uncached batches as succeed before error/exhaustion."""
    results: dict[str, ClusterAnalysisItem] = {}
    still_remaining = list(remaining)
    api_calls = 0
    batch_size = config.llm.batch_size
    sources_by_id = config.sources_by_id

    for idx in range(0, len(remaining), batch_size):
        if idx > 0 and inter_batch_delay_s > 0:
            time.sleep(inter_batch_delay_s)

        batch = remaining[idx : idx + batch_size]
        try:
            items = _call_batch_with_retries(client, model, batch, sources_by_id, retry_delays)
            api_calls += 1
        except Exception as exc:
            delta, reason = classify_error_cooldown(exc)
            store.set_model_cooldown(model, now_utc + delta, reason, now_utc=now_utc)
            break

        items_by_id = {item.cluster_id: item for item in items}
        matched_ids: set[str] = set()
        for rc in batch:
            item = items_by_id.get(rc.cluster.cluster_id)
            if item is not None:
                store.save_cluster_analysis(model, rc.cluster.cluster_hash, item, now_utc=now_utc)
                results[rc.cluster.cluster_id] = item
                matched_ids.add(rc.cluster.cluster_id)

        still_remaining = [
            rc for rc in still_remaining if rc.cluster.cluster_id not in matched_ids
        ]
        if not matched_ids:
            cooldown_delta, _ = classify_error_cooldown(ValueError("empty"))
            store.set_model_cooldown(
                model,
                now_utc + cooldown_delta,
                "empty_batch",
                now_utc=now_utc,
            )
            break

    return (results, still_remaining, api_calls)


def analyze_clusters(
    ranked: list[RankedCluster],
    store: NewsStore,
    config: AppConfig,
    client: Any | None = None,
    no_llm: bool = False,
    retry_delays: tuple[float, ...] = (2.0, 5.0),
    inter_batch_delay_s: float = 1.0,
    now_utc: datetime | None = None,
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

    active_client = client or create_genai_client(config)
    api_calls = 0

    for model in model_cascade:
        if not remaining:
            break
        if store.is_model_in_cooldown(model, now_utc=check_now):
            continue

        batch_results, remaining, calls = _run_single_model_on_remaining(
            remaining=remaining,
            model=model,
            store=store,
            config=config,
            client=active_client,
            retry_delays=retry_delays,
            inter_batch_delay_s=inter_batch_delay_s,
            now_utc=check_now,
        )
        api_calls += calls
        if batch_results:
            analyses.update(batch_results)
            models_contributing.add(model)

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
