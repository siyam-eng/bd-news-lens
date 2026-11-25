"""Bilingual event clustering using Gemini embeddings with offline TF-IDF fallback."""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from google.genai import types
from sklearn.cluster import AgglomerativeClustering
from sklearn.feature_extraction.text import TfidfVectorizer

from bdnews.config import AppConfig
from bdnews.models import Cluster, NormalizedArticle
from bdnews.pipeline.genai_client import classify_error_cooldown, create_genai_client
from bdnews.pipeline.glossary import extract_canonical_tokens
from bdnews.storage import NewsStore

_EMBED_BATCH_SIZE = 50
_MAX_CLUSTER_SPAN = timedelta(hours=48)
_MIN_INTRA_CLUSTER_SIM = 0.68
_OFFLINE_SAME_LANG_SIM = 0.42
_OFFLINE_CROSS_LANG_JACCARD = 0.55
_OFFLINE_CROSS_LANG_WINDOW = timedelta(hours=24)


def make_cluster_id(articles: list[NormalizedArticle]) -> str:
    """Compute a stable deterministic cluster ID from sorted member article IDs."""
    joined = "|".join(sorted(a.id for a in articles))
    return "c_" + hashlib.sha256(joined.encode()).hexdigest()[:12]


def _l2_normalize(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12:
        return vec.astype(np.float32)
    return (vec / norm).astype(np.float32)


def _split_by_time_span(
    group: list[NormalizedArticle],
    max_span: timedelta = _MAX_CLUSTER_SPAN,
) -> list[list[NormalizedArticle]]:
    if len(group) <= 1:
        return [group]
    sorted_group = sorted(group, key=lambda a: a.published_at)
    chunks: list[list[NormalizedArticle]] = [[sorted_group[0]]]
    for art in sorted_group[1:]:
        if art.published_at - chunks[-1][0].published_at <= max_span:
            chunks[-1].append(art)
        else:
            chunks.append([art])
    return chunks


def _enforce_intra_cluster_similarity(
    group_indices: list[int],
    sim_matrix: np.ndarray,
    min_sim: float = _MIN_INTRA_CLUSTER_SIM,
) -> list[list[int]]:
    """Split outlier articles so every cluster satisfies min pairwise cosine >= min_sim."""
    if len(group_indices) <= 1:
        return [group_indices]

    remaining = list(group_indices)
    outliers: list[list[int]] = []

    while len(remaining) >= 2:
        sub = sim_matrix[np.ix_(remaining, remaining)]
        min_pair = float(np.min(sub))
        if min_pair >= min_sim:
            break
        # Peel off the article with lowest average cosine similarity to the rest.
        row_sums = np.sum(sub, axis=1) - 1.0
        worst_pos = int(np.argmin(row_sums))
        worst_idx = remaining.pop(worst_pos)
        outliers.append([worst_idx])

    result = [remaining] if remaining else []
    result.extend(outliers)
    return result


class _UnionFind:
    def __init__(self, n: int, articles: list[NormalizedArticle]) -> None:
        self.parent = list(range(n))
        self.min_ts = [a.published_at for a in articles]
        self.max_ts = [a.published_at for a in articles]

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union_if_within_span(self, a: int, b: int, max_span: timedelta) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        new_min = min(self.min_ts[ra], self.min_ts[rb])
        new_max = max(self.max_ts[ra], self.max_ts[rb])
        if new_max - new_min > max_span:
            return False
        self.parent[rb] = ra
        self.min_ts[ra] = new_min
        self.max_ts[ra] = new_max
        return True


def _cluster_offline(articles: list[NormalizedArticle]) -> list[list[NormalizedArticle]]:
    n = len(articles)
    uf = _UnionFind(n, articles)

    # 1. Within-language TF-IDF char n-gram clustering
    for lang in ("bn", "en"):
        indices = [i for i, a in enumerate(articles) if a.language == lang]
        if len(indices) < 2:
            continue
        texts = [f"{articles[i].title} {articles[i].snippet[:200]}".strip() for i in indices]
        vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
        try:
            mat = vec.fit_transform(texts)
        except ValueError:
            continue
        sims = (mat @ mat.T).toarray()
        for r in range(len(indices)):
            for c in range(r + 1, len(indices)):
                if sims[r, c] >= _OFFLINE_SAME_LANG_SIM:
                    uf.union_if_within_span(indices[r], indices[c], _MAX_CLUSTER_SPAN)

    # 2. Cross-lingual entity + numeric overlap pass
    token_sets = [
        extract_canonical_tokens(f"{a.title} {a.snippet[:240]}") for a in articles
    ]
    for i in range(n):
        if len(token_sets[i]) < 2:
            continue
        for j in range(i + 1, n):
            if articles[i].language == articles[j].language:
                continue
            if len(token_sets[j]) < 2:
                continue
            if (
                abs(articles[i].published_at - articles[j].published_at)
                > _OFFLINE_CROSS_LANG_WINDOW
            ):
                continue
            inter = token_sets[i] & token_sets[j]
            if len(inter) < 2:
                continue
            union = token_sets[i] | token_sets[j]
            if len(inter) / len(union) >= _OFFLINE_CROSS_LANG_JACCARD:
                uf.union_if_within_span(i, j, _MAX_CLUSTER_SPAN)

    groups_by_root: dict[int, list[NormalizedArticle]] = {}
    for i, art in enumerate(articles):
        root = uf.find(i)
        groups_by_root.setdefault(root, []).append(art)
    return list(groups_by_root.values())


def _fetch_and_cache_embeddings(
    articles: list[NormalizedArticle],
    store: NewsStore,
    model: str,
    client: Any,
    inter_batch_delay_s: float = 0.5,
) -> dict[str, np.ndarray]:
    article_ids = [a.id for a in articles]
    missing_ids = store.get_missing_embedding_ids(article_ids, model)
    by_id = {a.id: a for a in articles}

    starts = list(range(0, len(missing_ids), _EMBED_BATCH_SIZE))
    for idx, start in enumerate(starts):
        if idx > 0 and inter_batch_delay_s > 0:
            time.sleep(inter_batch_delay_s)
        batch_ids = missing_ids[start : start + _EMBED_BATCH_SIZE]
        contents = [
            types.Content(
                parts=[
                    types.Part.from_text(
                        text=f"{by_id[aid].title}\n{by_id[aid].snippet[:120]}".strip()
                    )
                ]
            )
            for aid in batch_ids
        ]
        response = client.models.embed_content(
            model=model,
            contents=contents,
            config=types.EmbedContentConfig(
                task_type="CLUSTERING",
                output_dimensionality=768,
            ),
        )
        embeddings = getattr(response, "embeddings", None) or []
        if len(embeddings) != len(batch_ids):
            raise RuntimeError(
                f"Expected {len(batch_ids)} embeddings from {model}, got {len(embeddings)}"
            )
        to_save: dict[str, np.ndarray] = {}
        for aid, emb in zip(batch_ids, embeddings, strict=True):
            vec = _l2_normalize(np.asarray(emb.values, dtype=np.float32))
            to_save[aid] = vec
        store.save_embeddings(to_save, model)

    return store.load_embeddings(article_ids, model)


def _cluster_with_embeddings(
    articles: list[NormalizedArticle],
    vectors_by_id: dict[str, np.ndarray],
    threshold: float,
) -> list[list[NormalizedArticle]]:
    matrix = np.vstack([_l2_normalize(vectors_by_id[a.id]) for a in articles])
    sim_matrix = matrix @ matrix.T

    clustering = AgglomerativeClustering(
        n_clusters=None,
        metric="cosine",
        linkage="average",
        distance_threshold=1.0 - threshold,
    )
    labels = clustering.fit_predict(matrix)

    raw_groups: dict[int, list[int]] = {}
    for idx, label in enumerate(labels):
        raw_groups.setdefault(int(label), []).append(idx)

    final_groups: list[list[NormalizedArticle]] = []
    for idx_group in raw_groups.values():
        art_group = [articles[i] for i in idx_group]
        for time_chunk in _split_by_time_span(art_group, _MAX_CLUSTER_SPAN):
            if len(time_chunk) <= 1:
                final_groups.append(time_chunk)
                continue
            chunk_id_to_pos = {articles[i].id: i for i in idx_group}
            pos_list = [chunk_id_to_pos[a.id] for a in time_chunk]
            for clean_pos_list in _enforce_intra_cluster_similarity(
                pos_list, sim_matrix, _MIN_INTRA_CLUSTER_SIM
            ):
                final_groups.append([articles[p] for p in clean_pos_list])

    return final_groups


def _finalize_clusters(groups: list[list[NormalizedArticle]]) -> list[Cluster]:
    clusters: list[Cluster] = []
    for group in groups:
        sorted_arts = sorted(
            group,
            key=lambda a: (
                a.homepage_rank if a.homepage_rank is not None else 999,
                -a.published_at.timestamp(),
                a.id,
            ),
        )
        clusters.append(Cluster(cluster_id=make_cluster_id(sorted_arts), articles=sorted_arts))

    clusters.sort(
        key=lambda c: (
            -max(a.published_at.timestamp() for a in c.articles),
            c.cluster_id,
        )
    )
    return clusters


def cluster_articles(
    articles: list[NormalizedArticle],
    store: NewsStore,
    config: AppConfig,
    client: Any | None = None,
    no_llm: bool = False,
    now_utc: datetime | None = None,
    inter_batch_delay_s: float = 0.5,
) -> tuple[list[Cluster], str | None]:
    """Cluster articles across portals & languages, returning (clusters, embedding_model_used)."""
    if not articles:
        return ([], None)
    if len(articles) == 1:
        return (_finalize_clusters([articles]), None)

    use_llm = not no_llm and not config.llm.no_llm and (
        client is not None or bool(config.llm.api_key)
    )

    if use_llm:
        active_client = client or create_genai_client(config)
        check_now = now_utc or datetime.now(UTC)

        for embed_model in config.llm.embedding_models:
            if store.is_model_in_cooldown(embed_model, now_utc=check_now):
                continue
            try:
                vectors = _fetch_and_cache_embeddings(
                    articles,
                    store,
                    embed_model,
                    active_client,
                    inter_batch_delay_s=inter_batch_delay_s,
                )
                if len(vectors) == len(articles):
                    groups = _cluster_with_embeddings(
                        articles,
                        vectors,
                        threshold=config.llm.embedding_similarity_threshold,
                    )
                    return (_finalize_clusters(groups), embed_model)
            except Exception as exc:
                delta, reason = classify_error_cooldown(exc)
                store.set_model_cooldown(
                    embed_model,
                    check_now + delta,
                    reason,
                    now_utc=check_now,
                )
                continue

    return (_finalize_clusters(_cluster_offline(articles)), None)
