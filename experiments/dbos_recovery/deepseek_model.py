"""Construct the next-stage provider without reading unrelated credential stores."""

import os

from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.usage import UsageLimits


def make_model() -> OpenAIChatModel:
    key = next(
        (os.environ[name] for name in ("DEEPSEEK_API_KEY", "DS_API_KEY", "EPOCHGATE_API_KEY")
         if os.environ.get(name)),
        None,
    )
    if key is None:
        raise RuntimeError(
            "Set DEEPSEEK_API_KEY in the execution environment before online evaluation."
        )
    return OpenAIChatModel(
        os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        provider=OpenAIProvider(
            base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            api_key=key,
        ),
        settings={"temperature": 0, "max_tokens": 1024, "timeout": 30},
    )


def usage_limits() -> UsageLimits:
    """Apply an identical finite budget to both arms of the forthcoming pilot."""
    return UsageLimits(request_limit=12, tool_calls_limit=16, total_tokens_limit=24000)
