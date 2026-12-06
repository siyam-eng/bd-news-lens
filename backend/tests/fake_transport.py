"""Shared ModelTransport and CooldownStore test doubles for backend LLM tests."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from pydantic import BaseModel


class FakeModelError(Exception):
    """Simulated Gemini/Gemma API error carrying an optional HTTP status code."""

    def __init__(self, message: str = "API error", *, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class FakeModelTransport:
    """Injectable ModelTransport test adapter replacing bespoke SDK client mocks."""

    def __init__(
        self,
        *,
        generate_handler: Callable[[str, Any, Any], Any] | None = None,
        generate_responses: Sequence[Any] | None = None,
        fail_generate_models: set[str] | None = None,
        reject_structured_models: set[str] | None = None,
        embed_handler: Callable[[str, Any, Any], Any] | None = None,
        embed_responses: Sequence[Any] | None = None,
        embed_fail_models: set[str] | None = None,
        embed_vectors_by_substring: dict[str, Sequence[float]] | None = None,
        default_embed_vector: Sequence[float] = (0.0, 0.0, 0.0, 1.0),
    ) -> None:
        self._generate_handler = generate_handler
        self._generate_responses = (
            list(generate_responses) if generate_responses is not None else []
        )
        self._has_generate_queue = generate_responses is not None
        self.fail_generate_models = set(fail_generate_models or ())
        self.reject_structured_models = set(reject_structured_models or ())

        self._embed_handler = embed_handler
        self._embed_responses = list(embed_responses) if embed_responses is not None else []
        self._has_embed_queue = embed_responses is not None
        self.embed_fail_models = set(embed_fail_models or ())
        self.embed_vectors_by_substring = dict(embed_vectors_by_substring or {})
        self.default_embed_vector = list(default_embed_vector)

        self.generate_calls: list[tuple[str, Any, Any]] = []
        self.embed_calls: list[tuple[str, Any, Any]] = []

    @staticmethod
    def _wrap_generate_result(result: Any) -> Any:
        if isinstance(result, BaseModel):
            return SimpleNamespace(parsed=result, text=None)
        if isinstance(result, str):
            return SimpleNamespace(parsed=None, text=result)
        return result

    def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        self.generate_calls.append((model, contents, config))
        if (
            model in self.reject_structured_models
            and getattr(config, "response_mime_type", None) == "application/json"
        ):
            raise FakeModelError(
                "400 INVALID_ARGUMENT: Developer instruction is not enabled",
                code=400,
            )
        if model in self.fail_generate_models:
            raise FakeModelError(f"429 RESOURCE_EXHAUSTED on {model}", code=429)

        if self._has_generate_queue:
            if not self._generate_responses:
                raise RuntimeError(f"No more scripted generate_content responses for {model}")
            entry = self._generate_responses.pop(0)
            if isinstance(entry, Exception):
                raise entry
            if callable(entry):
                return self._wrap_generate_result(entry(model, contents, config))
            return self._wrap_generate_result(entry)

        if self._generate_handler is not None:
            return self._wrap_generate_result(self._generate_handler(model, contents, config))

        raise RuntimeError(f"No generate_handler or generate_responses configured for {model}")

    def embed_content(self, *, model: str, contents: Any, config: Any) -> Any:
        self.embed_calls.append((model, contents, config))
        if model in self.embed_fail_models:
            raise FakeModelError(f"429 RESOURCE_EXHAUSTED quota exceeded on {model}", code=429)

        if self._has_embed_queue:
            if not self._embed_responses:
                raise RuntimeError(f"No more scripted embed_content responses for {model}")
            entry = self._embed_responses.pop(0)
            if isinstance(entry, Exception):
                raise entry
            if callable(entry):
                return entry(model, contents, config)
            return entry

        if self._embed_handler is not None:
            return self._embed_handler(model, contents, config)

        items = []
        for entry in contents:
            parts = getattr(entry, "parts", None)
            text = (parts[0].text or "") if parts else str(entry)
            matched = list(self.default_embed_vector)
            for substr, vec in self.embed_vectors_by_substring.items():
                if substr in text:
                    matched = list(vec)
                    break
            items.append(SimpleNamespace(values=matched))
        return SimpleNamespace(embeddings=items)


class InMemoryCooldownStore:
    """In-memory CooldownStore implementation for direct LLM cascade unit tests."""

    def __init__(self) -> None:
        self.cooldowns: dict[str, tuple[datetime, str]] = {}

    def get_active_cooldowns(
        self, now_utc: datetime | None = None
    ) -> dict[str, tuple[datetime, str]]:
        ref = now_utc or datetime.now(UTC)
        return {
            model: (until, reason)
            for model, (until, reason) in self.cooldowns.items()
            if until > ref
        }

    def is_model_in_cooldown(self, model: str, now_utc: datetime | None = None) -> bool:
        ref = now_utc or datetime.now(UTC)
        entry = self.cooldowns.get(model)
        return entry is not None and entry[0] > ref

    def set_model_cooldown(
        self,
        model: str,
        cooldown_until: datetime,
        reason: str,
        now_utc: datetime | None = None,
    ) -> None:
        _ = now_utc
        self.cooldowns[model] = (cooldown_until, reason)
