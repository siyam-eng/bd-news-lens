"""End-to-end pipeline orchestrator and atomic digest.json exporter."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from bdnews.config import AppConfig, load_config
from bdnews.db import load_project_env
from bdnews.ingest.fetcher import ingest_all_sources
from bdnews.models import (
    DigestArticleItem,
    DigestModelsUsed,
    DigestStats,
    DigestV1,
    PipelineStage,
    RankedCluster,
    SourceHealthItem,
    SourceRunRecord,
    StoryCoverage,
    StoryItem,
)
from bdnews.pipeline.analyze import AnalysisResult, analyze_clusters, fallback_native_fields
from bdnews.pipeline.cluster import cluster_articles
from bdnews.pipeline.genai_client import (
    CompositeCooldownStore,
    CooldownStore,
    LazySqliteCooldownStore,
    ModelTransport,
)
from bdnews.pipeline.rank import rank_clusters
from bdnews.storage import NewsStore

DHAKA_TZ = ZoneInfo("Asia/Dhaka")


def _atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}"
    try:
        with tmp_path.open("w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _build_digest(
    config: AppConfig,
    ranked: list[RankedCluster],
    analysis: AnalysisResult,
    source_records: list[SourceRunRecord],
    articles_in_window: int,
    embedding_model_used: str | None,
    now_utc: datetime,
) -> DigestV1:
    sources_by_id = config.sources_by_id
    now_bst = now_utc.astimezone(DHAKA_TZ)
    generated_at_bst = now_bst.strftime("%Y-%m-%d %H:%M BDT")

    source_health: list[SourceHealthItem] = []
    synced_count = 0
    for rec in source_records:
        src = sources_by_id.get(rec.source_id)
        if src is None:
            continue
        if rec.status in {"ok", "partial"}:
            synced_count += 1
        source_health.append(
            SourceHealthItem(
                source_id=src.id,
                name=src.name,
                name_bn=src.name_bn,
                language=src.language,
                perspective=src.perspective,
                status=rec.status,
                articles_found=rec.articles_found,
                new_articles=rec.new_articles,
                latency_ms=rec.latency_ms,
                error_message=rec.error_message,
            )
        )

    stories: list[StoryItem] = []
    blindspots_count = 0

    for rank_idx, rc in enumerate(ranked, start=1):
        cluster = rc.cluster
        if rc.is_blindspot:
            blindspots_count += 1

        native_en, native_bn, heur_topic = fallback_native_fields(cluster, sources_by_id)
        item = analysis.analyses_by_cluster.get(cluster.cluster_id)

        if item is not None:
            headline_en = item.headline_en
            headline_bn = item.headline_bn
            summary_en: str | None = item.summary_en
            summary_bn: str | None = item.summary_bn
            framing_en = item.framing_en
            framing_bn = item.framing_bn
            topic = item.topic
        else:
            headline_en = native_en
            headline_bn = native_bn
            summary_en = None
            summary_bn = None
            framing_en = []
            framing_bn = []
            topic = heur_topic

        unique_orgs = len({a.org_group for a in cluster.articles})
        bangla_count = sum(1 for a in cluster.articles if a.language == "bn")
        english_count = sum(1 for a in cluster.articles if a.language == "en")

        by_perspective: dict[str, int] = {}
        digest_articles: list[DigestArticleItem] = []
        for art in cluster.articles:
            src = sources_by_id.get(art.source_id)
            persp = src.perspective if src else "mainstream_liberal"
            by_perspective[persp] = by_perspective.get(persp, 0) + 1
            digest_articles.append(
                DigestArticleItem(
                    id=art.id,
                    source_id=art.source_id,
                    source_name=src.name if src else art.source_id,
                    source_name_bn=src.name_bn if src else art.source_id,
                    language=art.language,
                    perspective=persp,
                    title=art.title,
                    snippet=art.snippet,
                    url=art.url,
                    published_at=art.published_at,
                    homepage_rank=art.homepage_rank,
                )
            )

        latest_pub = max(a.published_at for a in cluster.articles)
        stories.append(
            StoryItem(
                cluster_id=cluster.cluster_id,
                rank=rank_idx,
                importance_score=rc.importance_score,
                score_breakdown=rc.score_breakdown,
                topic=topic,
                is_blindspot=rc.is_blindspot,
                blindspot_type=rc.blindspot_type,
                blindspot_label_en=rc.blindspot_label_en,
                blindspot_label_bn=rc.blindspot_label_bn,
                headline_en=headline_en,
                headline_bn=headline_bn,
                summary_en=summary_en,
                summary_bn=summary_bn,
                framing_en=framing_en,
                framing_bn=framing_bn,
                latest_published_at=latest_pub,
                coverage=StoryCoverage(
                    article_count=len(cluster.articles),
                    unique_orgs=unique_orgs,
                    bangla_count=bangla_count,
                    english_count=english_count,
                    by_perspective=by_perspective,
                ),
                articles=digest_articles,
            )
        )

    return DigestV1(
        schema_version=1,
        generated_at=now_utc,
        generated_at_bst=generated_at_bst,
        llm_mode=analysis.llm_mode,
        models_used=DigestModelsUsed(
            embedding=embedding_model_used,
            analysis=analysis.analysis_model_used,
        ),
        stats=DigestStats(
            sources_total=len(config.sources),
            sources_synced=synced_count,
            articles_in_window=articles_in_window,
            stories_total=len(stories),
            stories_analyzed=analysis.stories_analyzed,
            blindspots_count=blindspots_count,
            api_calls_made=analysis.api_calls_made,
            cache_hits=analysis.cache_hits,
        ),
        perspectives_meta=config.perspectives,
        source_health=source_health,
        stories=stories,
    )


async def run_pipeline_async(
    config_path: Path,
    db_path: Path,
    export_dir: Path,
    *,
    no_llm: bool = False,
    stage_callback: Callable[[PipelineStage, str | None], None] | None = None,
    http_client: httpx.AsyncClient | None = None,
    genai_client: Any | None = None,
    model_transport: ModelTransport | None = None,
    cooldown_store: CooldownStore | None = None,
    editorials_db_path: Path | None = None,
    polite_delay_s: float = 0.4,
    retry_delays: tuple[float, ...] = (2.0, 5.0),
    now_utc: datetime | None = None,
    database_url: str | None = None,
    unpooled_url: str | None = None,
) -> DigestV1:
    """Execute the full BD News Lens pipeline asynchronously and export digest.json."""
    load_project_env(config_path)

    config = load_config(config_path)
    effective_no_llm = no_llm or config.llm.no_llm
    timestamp = now_utc or datetime.now(UTC)
    run_id = timestamp.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]

    def _emit(stage: PipelineStage, detail: str | None = None) -> None:
        if stage_callback is not None:
            stage_callback(stage, detail)

    with NewsStore(db_path, database_url=database_url, unpooled_url=unpooled_url) as store:
        effective_cooldown_store: CooldownStore = store
        if cooldown_store is not None:
            effective_cooldown_store = cooldown_store
        elif (
            store.backend == "sqlite"
            and editorials_db_path is not None
            and editorials_db_path != db_path
        ):
            effective_cooldown_store = CompositeCooldownStore(
                [store, LazySqliteCooldownStore(editorials_db_path, create_on_write=False)]
            )

        _emit("ingesting", f"Syncing {len(config.sources)} portals")
        _, source_records = await ingest_all_sources(
            config=config,
            store=store,
            run_id=run_id,
            client=http_client,
            polite_delay_s=polite_delay_s,
            persist=True,
            now_utc=timestamp,
        )

        active_articles = store.get_active_articles(
            window_hours=config.ranking.active_window_hours,
            now_utc=timestamp,
        )

        _emit("clustering", f"Clustering {len(active_articles)} articles")
        clusters, embedding_model_used = await asyncio.to_thread(
            cluster_articles,
            active_articles,
            store,
            config,
            genai_client,
            effective_no_llm,
            timestamp,
            transport=model_transport,
            cooldown_store=effective_cooldown_store,
        )

        _emit("ranking", f"Scoring {len(clusters)} story clusters")
        provisional_ranked = rank_clusters(
            clusters,
            sources_by_id=config.sources_by_id,
            config=config.ranking,
            now_utc=timestamp,
        )

        _emit("analyzing", "Synthesizing bilingual framing comparisons")
        analysis = await asyncio.to_thread(
            analyze_clusters,
            provisional_ranked,
            store,
            config,
            genai_client,
            effective_no_llm,
            retry_delays,
            1.0,
            timestamp,
            transport=model_transport,
            cooldown_store=effective_cooldown_store,
        )

        llm_metrics = {
            cid: (item.significance, item.is_low_value)
            for cid, item in analysis.analyses_by_cluster.items()
        }
        final_ranked = rank_clusters(
            clusters,
            sources_by_id=config.sources_by_id,
            config=config.ranking,
            now_utc=timestamp,
            llm_metrics=llm_metrics,
        )

        _emit("exporting", "Writing digest.json snapshot")
        digest = _build_digest(
            config=config,
            ranked=final_ranked,
            analysis=analysis,
            source_records=source_records,
            articles_in_window=len(active_articles),
            embedding_model_used=embedding_model_used,
            now_utc=timestamp,
        )

        store.prune_old_data(timestamp)

    json_payload = digest.model_dump_json(indent=2)
    bst_date = timestamp.astimezone(DHAKA_TZ).strftime("%Y-%m-%d")
    _atomic_write_text(export_dir / "digest.json", json_payload)
    _atomic_write_text(export_dir / "archive" / f"{bst_date}.json", json_payload)

    _emit("idle", None)
    return digest


def run_pipeline(
    config_path: Path,
    db_path: Path,
    export_dir: Path,
    *,
    no_llm: bool = False,
    stage_callback: Callable[[PipelineStage, str | None], None] | None = None,
    http_client: httpx.AsyncClient | None = None,
    genai_client: Any | None = None,
    model_transport: ModelTransport | None = None,
    cooldown_store: CooldownStore | None = None,
    editorials_db_path: Path | None = None,
    polite_delay_s: float = 0.4,
    retry_delays: tuple[float, ...] = (2.0, 5.0),
    now_utc: datetime | None = None,
    database_url: str | None = None,
    unpooled_url: str | None = None,
) -> DigestV1:
    """Synchronous wrapper around run_pipeline_async for CLI and sync tests."""
    return asyncio.run(
        run_pipeline_async(
            config_path=config_path,
            db_path=db_path,
            export_dir=export_dir,
            no_llm=no_llm,
            stage_callback=stage_callback,
            http_client=http_client,
            genai_client=genai_client,
            model_transport=model_transport,
            cooldown_store=cooldown_store,
            editorials_db_path=editorials_db_path,
            polite_delay_s=polite_delay_s,
            retry_delays=retry_delays,
            now_utc=now_utc,
            database_url=database_url,
            unpooled_url=unpooled_url,
        )
    )
