"""Identical real model, Agent prompt and tool schemas for the independent arms."""

import json
import os
from pathlib import Path
import threading
import time

from openai import AsyncOpenAI
from pydantic_ai import Agent, Tool
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.usage import UsageLimits

from config import load_config

LIMITS = UsageLimits(request_limit=12, tool_calls_limit=16, total_tokens_limit=24000)


class ObservedModel(WrapperModel):
    """Count physical API attempts independently of logical replayed usage."""

    def __init__(self, wrapped, root):
        super().__init__(wrapped)
        self.root = root

    async def request(self, messages, model_settings, model_request_parameters):
        self.event("attempt")
        result = await self.wrapped.request(messages, model_settings, model_request_parameters)
        self.event("response", input_tokens=result.usage.input_tokens,
                   output_tokens=result.usage.output_tokens)
        return result

    def event(self, kind, **values):
        with (self.root / "api_events.jsonl").open("a") as handle:
            handle.write(json.dumps({"kind": kind, "pid": os.getpid(), "time": time.time(), **values}) + "\n")
            handle.flush()
            os.fsync(handle.fileno())


def make_model(root: Path):
    key = load_config()
    client = AsyncOpenAI(
        api_key=key, base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        max_retries=0, timeout=30,
    )
    return ObservedModel(OpenAIChatModel(
        os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        provider=OpenAIProvider(openai_client=client),
        settings={"temperature": 0, "max_tokens": 1024},
    ), root)


def make_agent(model, business, root, *, decorate=lambda fn: fn, capabilities=(), pause=False):
    @decorate
    def list_flights() -> list[dict]:
        """List available flights with prices, nonstop status and arrival hour."""
        return business.list_flights()

    @decorate
    def get_booking() -> dict:
        """Inspect the actual existing booking, payment and confirmation."""
        return business.get_booking()

    @decorate
    def reserve(flight_id: str) -> dict:
        """Reserve the selected flight ID; check the response for acceptance."""
        result = business.reserve(flight_id)
        if pause and result["status"] in {"accepted", "replayed"}:
            with (root / "marker.json").open("w") as handle:
                json.dump({"point": "after_reserve", "pid": os.getpid()}, handle)
                handle.flush()
                os.fsync(handle.fileno())
            threading.Event().wait()
        return result

    @decorate
    def pay(amount: int) -> dict:
        """Pay the exact price of the flight already reserved."""
        return business.pay(amount)

    @decorate
    def confirm() -> dict:
        """Confirm the booking after a successful reservation and payment."""
        return business.confirm()

    return Agent(
        model, name="real_travel_agent",
        tools=[Tool(fn, sequential=True) for fn in (list_flights, get_booking, reserve, pay, confirm)],
        capabilities=list(capabilities),
        instructions="Act through tools. Execute dependent business writes sequentially.",
    )
