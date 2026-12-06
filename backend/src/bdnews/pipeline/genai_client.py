"""Deep Gemini/Gemma LLM cascade, transport seam, cooldowns, embeddings, and settings."""

from __future__ import annotations

import os
import re
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import numpy as np
from google import genai
from google.genai import types
from pydantic import BaseModel

from bdnews.config import DEFAULT_ANALYSIS_MODELS, AppConfig, load_config
from bdnews.db import from_iso_utc as _from_iso_utc
from bdnews.db import to_iso_utc as _to_iso_utc

_RETRY_DELAY_RE = re.compile(r"retryDelay['\"]?\s*:\s*['\"]?(\d+)(?:\.\d+)?s", re.IGNORECASE)
_RETRY_IN_RE = re.compile(r"retry in\s+(?:(\d+)h)?(?:(\d+)m)?(\d+)(?:\.\d+)?s", re.IGNORECASE)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.DOTALL)
_NO_LLM_TRUE_VALUES = {"1", "true", "yes", "on"}


@runtime_checkable
class ModelTransport(Protocol):
    """Transport seam wrapping Gemini/Gemma content generation and embeddings."""

    def generate_content(self, *, model: str, contents: Any, config: Any) -> Any: ...

    def embed_content(self, *, model: str, contents: Any, config: Any) -> Any: ...


@runtime_checkable
class CooldownStore(Protocol):
    """Persistence seam for tracking active model cooldowns."""

    def get_active_cooldowns(
        self, now_utc: datetime | None = None
    ) -> dict[str, tuple[datetime, str]]: ...

    def is_model_in_cooldown(
        self, model: str, now_utc: datetime | None = None
    ) -> bool: ...

    def set_model_cooldown(
        self,
        model: str,
        cooldown_until: datetime,
        reason: str,
        now_utc: datetime | None = None,
    ) -> None: ...


@runtime_checkable
class EmbeddingCacheStore(Protocol):
    """Persistence seam for cached embedding vectors."""

    def get_missing_embedding_ids(
        self, article_ids: Sequence[str], model: str
    ) -> list[str]: ...

    def save_embeddings(
        self,
        vectors: dict[str, np.ndarray],
        model: str,
        now_utc: datetime | None = None,
    ) -> None: ...

    def load_embeddings(
        self, article_ids: Sequence[str], model: str
    ) -> dict[str, np.ndarray]: ...


class GenAIModelTransport:
    """Production ModelTransport adapter backed by google.genai.Client."""

    def __init__(self, client: genai.Client | Any) -> None:
        self._client = client

    @property
    def client(self) -> Any:
        """Expose the underlying google-genai client for inspection if needed."""
        return self._client

    def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        return self._client.models.generate_content(
            model=model,
            contents=contents,
            config=config,
        )

    def embed_content(self, *, model: str, contents: Any, config: Any) -> Any:
        return self._client.models.embed_content(
            model=model,
            contents=contents,
            config=config,
        )


class CompositeCooldownStore:
    """CooldownStore adapter merging reads and fanning out writes across local stores."""

    def __init__(self, stores: Sequence[CooldownStore]) -> None:
        self._stores = list(stores)

    def get_active_cooldowns(
        self, now_utc: datetime | None = None
    ) -> dict[str, tuple[datetime, str]]:
        merged: dict[str, tuple[datetime, str]] = {}
        for store in self._stores:
            for model, (until, reason) in store.get_active_cooldowns(now_utc=now_utc).items():
                existing = merged.get(model)
                if existing is None or until > existing[0]:
                    merged[model] = (until, reason)
        return merged

    def is_model_in_cooldown(self, model: str, now_utc: datetime | None = None) -> bool:
        return any(store.is_model_in_cooldown(model, now_utc=now_utc) for store in self._stores)

    def set_model_cooldown(
        self,
        model: str,
        cooldown_until: datetime,
        reason: str,
        now_utc: datetime | None = None,
    ) -> None:
        for store in self._stores:
            store.set_model_cooldown(model, cooldown_until, reason, now_utc=now_utc)


class LazySqliteCooldownStore:
    """Lightweight SQLite CooldownStore for sibling DB files without eager file creation."""

    def __init__(self, db_path: Path, *, create_on_write: bool = False) -> None:
        self._db_path = Path(db_path)
        self._create_on_write = create_on_write

    def _resolve_read_table(self, conn: sqlite3.Connection) -> str | None:
        for candidate in ("model_cooldowns", "editorial_model_cooldowns"):
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (candidate,),
            ).fetchone()
            if row is not None:
                return candidate
        return None

    def get_active_cooldowns(
        self, now_utc: datetime | None = None
    ) -> dict[str, tuple[datetime, str]]:
        if not self._db_path.is_file():
            return {}
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        conn = sqlite3.connect(self._db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            table = self._resolve_read_table(conn)
            if table is None:
                return {}
            rows = conn.execute(
                f"SELECT model, cooldown_until, reason FROM {table} WHERE cooldown_until > ?",
                (now_iso,),
            ).fetchall()
            return {
                str(row["model"]): (
                    _from_iso_utc(str(row["cooldown_until"])),
                    str(row["reason"]),
                )
                for row in rows
            }
        finally:
            conn.close()

    def is_model_in_cooldown(self, model: str, now_utc: datetime | None = None) -> bool:
        if not self._db_path.is_file():
            return False
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        conn = sqlite3.connect(self._db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            table = self._resolve_read_table(conn)
            if table is None:
                return False
            row = conn.execute(
                f"SELECT cooldown_until FROM {table} WHERE model = ?",
                (model,),
            ).fetchone()
            if row is None:
                return False
            return str(row["cooldown_until"]) > now_iso
        finally:
            conn.close()

    def set_model_cooldown(
        self,
        model: str,
        cooldown_until: datetime,
        reason: str,
        now_utc: datetime | None = None,
    ) -> None:
        if not self._create_on_write and not self._db_path.is_file():
            return
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        now_iso = _to_iso_utc(now_utc or datetime.now(UTC))
        until_iso = _to_iso_utc(cooldown_until)
        conn = sqlite3.connect(self._db_path, timeout=5.0)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS model_cooldowns (
                    model           TEXT PRIMARY KEY,
                    cooldown_until  TEXT NOT NULL,
                    reason          TEXT NOT NULL,
                    updated_at      TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                INSERT INTO model_cooldowns (model, cooldown_until, reason, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (model) DO UPDATE SET
                    cooldown_until = EXCLUDED.cooldown_until,
                    reason = EXCLUDED.reason,
                    updated_at = EXCLUDED.updated_at
                """,
                (model, until_iso, reason, now_iso),
            )
            conn.commit()
        finally:
            conn.close()


def create_genai_client(
    config: AppConfig | None = None,
    *,
    api_key: str | None = None,
    timeout_seconds: int = 60,
) -> genai.Client:
    """Create a Gemini client using configured timeout (ms) and disabling hidden SDK retries."""
    resolved_key = config.llm.api_key if config is not None else api_key
    resolved_timeout = config.llm.timeout_seconds if config is not None else timeout_seconds
    return genai.Client(
        api_key=resolved_key,
        http_options=types.HttpOptions(
            timeout=resolved_timeout * 1000,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


def coerce_model_transport(
    transport: ModelTransport | None = None,
    *,
    client: Any | None = None,
    config: AppConfig | None = None,
    api_key: str | None = None,
    timeout_seconds: int = 60,
) -> ModelTransport:
    """Resolve an explicit ModelTransport, legacy client/models object, or new GenAI client."""
    if transport is not None:
        return transport
    if client is not None:
        if hasattr(client, "models"):
            return GenAIModelTransport(client)
        if hasattr(client, "generate_content") or hasattr(client, "embed_content"):
            return client  # type: ignore[return-value]
        return GenAIModelTransport(client)
    return GenAIModelTransport(
        create_genai_client(config, api_key=api_key, timeout_seconds=timeout_seconds)
    )


def resolve_llm_settings(
    sources_config: Path | None = None,
    *,
    no_llm: bool = False,
    env: Mapping[str, str] | None = None,
) -> tuple[str | None, list[str], int]:
    """Resolve (api_key, analysis_models, timeout_seconds) without exposing secrets."""
    if sources_config is not None and sources_config.is_file():
        app_cfg = load_config(sources_config, env=env)
        api_key = None if (no_llm or app_cfg.llm.no_llm) else app_cfg.llm.api_key
        return (api_key, list(app_cfg.llm.analysis_models), app_cfg.llm.timeout_seconds)

    environ = os.environ if env is None else env
    no_llm_raw = environ.get("BDNEWS_NO_LLM", "").strip().lower()
    if no_llm or no_llm_raw in _NO_LLM_TRUE_VALUES:
        return (None, list(DEFAULT_ANALYSIS_MODELS), 60)
    raw_key = environ.get("GEMINI_API_KEY", "").strip() or None
    return (raw_key, list(DEFAULT_ANALYSIS_MODELS), 60)


def _extract_retry_seconds(message: str) -> int | None:
    match = _RETRY_DELAY_RE.search(message)
    if match:
        return int(match.group(1))
    in_match = _RETRY_IN_RE.search(message)
    if in_match:
        hours = int(in_match.group(1) or 0)
        mins = int(in_match.group(2) or 0)
        secs = int(in_match.group(3) or 0)
        return hours * 3600 + mins * 60 + secs
    return None


def classify_error_cooldown(exc: Exception) -> tuple[timedelta, str]:
    """Classify a Gemini/Gemma API failure into (cooldown_duration, reason_code)."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    msg = str(exc)
    lower = msg.lower()

    if code == 404 or "not_found" in lower or "is no longer available" in lower:
        return (timedelta(days=7), "not_found")

    if code == 429 or any(
        marker in lower for marker in ("429", "resource_exhausted", "quota", "rate limit")
    ):
        retry_secs = _extract_retry_seconds(msg)
        if "limit: 0" in lower or "perday" in lower or "per day" in lower:
            secs = max(3600, min(86400, retry_secs)) if retry_secs else 12 * 3600
            return (timedelta(seconds=secs), "quota_daily_or_zero")
        secs = max(60, min(600, retry_secs)) if retry_secs else 90
        return (timedelta(seconds=secs), "rate_limit_minute")

    if code in {503, 504} or any(
        marker in lower
        for marker in ("503", "unavailable", "504", "deadline_exceeded", "timed out", "timeout")
    ):
        return (timedelta(minutes=5), "transient_unavailable")

    return (timedelta(minutes=3), "api_error")


def is_fast_fail_error(exc: Exception) -> bool:
    """Return True if an exception should skip remaining retries and cool down immediately."""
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


def is_unsupported_structured_error(exc: Exception) -> bool:
    """Return True when a 400 error indicates Gemma/model rejects JSON schema or system prompt."""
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


def extract_json_text(raw: str) -> str:
    """Strip Markdown JSON fences and extract the outer JSON object payload."""
    cleaned = _FENCE_RE.sub("", raw.strip()).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def parse_structured_response[TResponse: BaseModel](
    response: Any,
    response_schema: type[TResponse],
    model: str,
) -> list[Any]:
    """Parse a generate_content response against a Pydantic batch schema with `.items`."""
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, response_schema):
        return list(parsed.items)  # type: ignore[attr-defined]
    if isinstance(parsed, dict):
        validated = response_schema.model_validate(parsed)
        return list(validated.items)  # type: ignore[attr-defined]
    text = getattr(response, "text", None)
    if not text:
        raise ValueError(f"Empty response from model {model}")
    validated = response_schema.model_validate_json(extract_json_text(text))
    return list(validated.items)  # type: ignore[attr-defined]


def call_structured_with_fallback[TResponse: BaseModel](
    transport: ModelTransport,
    *,
    model: str,
    prompt: str,
    system_instruction: str,
    plain_json_guide: str,
    response_schema: type[TResponse],
    retry_delays: Sequence[float] = (2.0, 5.0),
    temperature: float = 0.2,
) -> list[Any]:
    """Call structured JSON generation with Gemma 400 plain-JSON fallback and transient retries."""
    structured_cfg = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=temperature,
        response_mime_type="application/json",
        response_schema=response_schema,
    )

    last_exc: Exception | None = None
    for attempt in range(len(retry_delays) + 1):
        try:
            response = transport.generate_content(
                model=model,
                contents=prompt,
                config=structured_cfg,
            )
            return parse_structured_response(response, response_schema, model)
        except Exception as exc:
            last_exc = exc
            if is_unsupported_structured_error(exc):
                plain_prompt = f"{system_instruction}\n\n{plain_json_guide}\n\n{prompt}"
                plain_cfg = types.GenerateContentConfig(temperature=temperature)
                plain_resp = transport.generate_content(
                    model=model,
                    contents=plain_prompt,
                    config=plain_cfg,
                )
                return parse_structured_response(plain_resp, response_schema, model)

            if is_fast_fail_error(exc) or attempt >= len(retry_delays):
                raise
            delay = retry_delays[attempt]
            if delay > 0:
                time.sleep(delay)

    assert last_exc is not None
    raise last_exc


@dataclass
class StructuredCascadeResult:
    """Telemetry and leftover items from a multi-model structured batch cascade."""

    api_calls_made: int
    matched_count: int
    models_used: list[str]
    last_model_used: str | None
    remaining: list[Any]


def run_structured_batch_cascade[TItem, TResponse: BaseModel, TRespItem](
    items: Sequence[TItem],
    *,
    models: Sequence[str],
    transport: ModelTransport,
    cooldown_store: CooldownStore,
    system_instruction: str,
    plain_json_guide: str,
    response_schema: type[TResponse],
    prompt_builder: Callable[[Sequence[TItem]], str],
    item_id: Callable[[TItem], str],
    response_item_id: Callable[[TRespItem], str],
    on_match: Callable[[TItem, TRespItem, str], None],
    batch_size: int = 6,
    retry_delays: Sequence[float] = (2.0, 5.0),
    inter_batch_delay_s: float = 1.0,
    temperature: float = 0.2,
    now_utc: datetime | None = None,
) -> StructuredCascadeResult:
    """Execute batched structured generation across models with cooldowns and fallback."""
    ref_utc = now_utc or datetime.now(UTC)
    active_cooldowns = cooldown_store.get_active_cooldowns(now_utc=ref_utc)
    remaining = list(items)
    api_calls_made = 0
    matched_count = 0
    models_used: list[str] = []
    last_model_used: str | None = None

    for model in models:
        if not remaining:
            break
        if model in active_cooldowns:
            continue

        unmatched_for_model: list[TItem] = []
        for idx in range(0, len(remaining), batch_size):
            if idx > 0 and inter_batch_delay_s > 0:
                time.sleep(inter_batch_delay_s)

            batch = remaining[idx : idx + batch_size]
            prompt = prompt_builder(batch)
            try:
                response_items = call_structured_with_fallback(
                    transport,
                    model=model,
                    prompt=prompt,
                    system_instruction=system_instruction,
                    plain_json_guide=plain_json_guide,
                    response_schema=response_schema,
                    retry_delays=retry_delays,
                    temperature=temperature,
                )
                api_calls_made += 1
            except Exception as exc:
                delta, reason = classify_error_cooldown(exc)
                until = ref_utc + delta
                cooldown_store.set_model_cooldown(model, until, reason, now_utc=ref_utc)
                active_cooldowns[model] = (until, reason)
                remaining = unmatched_for_model + remaining[idx:]
                break

            resp_by_id = {response_item_id(r): r for r in response_items}
            matched_ids: set[str] = set()
            for item in batch:
                iid = item_id(item)
                resp_item = resp_by_id.get(iid)
                if resp_item is None:
                    unmatched_for_model.append(item)
                    continue
                on_match(item, resp_item, model)
                matched_ids.add(iid)
                matched_count += 1
                if model not in models_used:
                    models_used.append(model)
                last_model_used = model

            if not matched_ids:
                cooldown_delta, _ = classify_error_cooldown(ValueError("empty"))
                until = ref_utc + cooldown_delta
                cooldown_store.set_model_cooldown(model, until, "empty_batch", now_utc=ref_utc)
                active_cooldowns[model] = (until, "empty_batch")
                remaining = unmatched_for_model + remaining[idx + len(batch) :]
                break
        else:
            remaining = unmatched_for_model

    return StructuredCascadeResult(
        api_calls_made=api_calls_made,
        matched_count=matched_count,
        models_used=models_used,
        last_model_used=last_model_used,
        remaining=remaining,
    )


def l2_normalize(vec: np.ndarray) -> np.ndarray:
    """L2-normalize a 1D embedding vector as float32."""
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12:
        return vec.astype(np.float32)
    return (vec / norm).astype(np.float32)


def run_embedding_cascade[TItem](
    items: Sequence[TItem],
    *,
    embedding_models: Sequence[str],
    transport: ModelTransport,
    cooldown_store: CooldownStore,
    embedding_store: EmbeddingCacheStore,
    item_id: Callable[[TItem], str],
    text_builder: Callable[[TItem], str],
    batch_size: int = 50,
    inter_batch_delay_s: float = 0.5,
    task_type: str = "CLUSTERING",
    output_dimensionality: int = 768,
    now_utc: datetime | None = None,
) -> tuple[dict[str, np.ndarray] | None, str | None]:
    """Fetch, L2-normalize, and cache embeddings across models with cooldown fallback."""
    if not items:
        return ({}, None)
    ref_utc = now_utc or datetime.now(UTC)
    all_ids = [item_id(item) for item in items]
    by_id = {item_id(item): item for item in items}
    active_cooldowns = cooldown_store.get_active_cooldowns(now_utc=ref_utc)

    for embed_model in embedding_models:
        if embed_model in active_cooldowns:
            continue
        try:
            missing_ids = embedding_store.get_missing_embedding_ids(all_ids, embed_model)
            starts = list(range(0, len(missing_ids), batch_size))
            for idx, start in enumerate(starts):
                if idx > 0 and inter_batch_delay_s > 0:
                    time.sleep(inter_batch_delay_s)
                batch_ids = missing_ids[start : start + batch_size]
                contents = [
                    types.Content(
                        parts=[types.Part.from_text(text=text_builder(by_id[aid]))]
                    )
                    for aid in batch_ids
                ]
                response = transport.embed_content(
                    model=embed_model,
                    contents=contents,
                    config=types.EmbedContentConfig(
                        task_type=task_type,
                        output_dimensionality=output_dimensionality,
                    ),
                )
                embeddings = getattr(response, "embeddings", None) or []
                if len(embeddings) != len(batch_ids):
                    raise RuntimeError(
                        f"Expected {len(batch_ids)} embeddings from {embed_model}, "
                        f"got {len(embeddings)}"
                    )
                to_save = {
                    aid: l2_normalize(np.asarray(emb.values, dtype=np.float32))
                    for aid, emb in zip(batch_ids, embeddings, strict=True)
                }
                embedding_store.save_embeddings(to_save, embed_model, now_utc=ref_utc)

            vectors = embedding_store.load_embeddings(all_ids, embed_model)
            if len(vectors) == len(items):
                return (vectors, embed_model)
        except Exception as exc:
            delta, reason = classify_error_cooldown(exc)
            until = ref_utc + delta
            cooldown_store.set_model_cooldown(embed_model, until, reason, now_utc=ref_utc)
            active_cooldowns[embed_model] = (until, reason)
            continue

    return (None, None)
