"""Explicit V4 factory; frozen V2/V3 model factories remain unchanged."""

import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent_integration"))
from common import ObservedModel
from config import load_config
from gateway import CLIENT_TIMEOUT_SECONDS
from openai import AsyncOpenAI
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider


def make_model(root):
    client = AsyncOpenAI(
        api_key=load_config(), base_url=os.environ["DEEPSEEK_BASE_URL"],
        max_retries=0, timeout=CLIENT_TIMEOUT_SECONDS,
    )
    return ObservedModel(OpenAIChatModel(
        "deepseek-chat", provider=OpenAIProvider(openai_client=client),
        settings={"temperature": 0, "max_tokens": 1024},
    ), root)
