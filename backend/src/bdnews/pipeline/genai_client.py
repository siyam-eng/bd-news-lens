"""Factory for configuring bounded-timeout, single-attempt google-genai clients."""

from __future__ import annotations

from google import genai
from google.genai import types

from bdnews.config import AppConfig


def create_genai_client(config: AppConfig) -> genai.Client:
    """Create a Gemini client using configured timeout (ms) and disabling hidden SDK retries."""
    return genai.Client(
        api_key=config.llm.api_key,
        http_options=types.HttpOptions(
            timeout=config.llm.timeout_seconds * 1000,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )
