"""One absolute upstream deadline for JSON and SSE; no model retries."""

import asyncio
from dataclasses import dataclass
import json
import time

import httpx

MODEL_DEADLINE_SECONDS = 180
CLIENT_TIMEOUT_SECONDS = 240
CASE_DEADLINE_SECONDS = 1200


@dataclass
class Reply:
    status: int
    content_type: str
    data: bytes
    usage: list
    error: str | None
    elapsed_seconds: float


async def forward(url, key, body, *, deadline=MODEL_DEADLINE_SECONDS):
    """Buffer upstream to make timeout a valid HTTP error, including for SSE.

    This changes delivery latency, not provider generation or native Agent logic.
    Both client modes receive complete responses or the same terminal error.
    Usage observed before truncation is retained; missing usage stays missing.
    """
    started = time.monotonic()
    observed = []
    data = bytearray()
    stream = bool(body.get("stream"))
    try:
        async with asyncio.timeout(deadline):
            async with httpx.AsyncClient(timeout=None, trust_env=False) as client:
                async with client.stream(
                    "POST", url, json=body,
                    headers={"Authorization": f"Bearer {key}"},
                ) as response:
                    content_type = response.headers.get("content-type", "application/json")
                    if stream and response.status_code == 200:
                        done = False
                        async for line in response.aiter_lines():
                            data.extend(line.encode() + b"\n")
                            if line.startswith("data:"):
                                value = line[5:].strip()
                                if value == "[DONE]":
                                    done = True
                                elif value:
                                    chunk = json.loads(value)
                                    if chunk.get("usage"):
                                        observed.append(chunk["usage"])
                        if not done:
                            raise ValueError("SSE ended without [DONE]")
                    else:
                        async for chunk in response.aiter_bytes():
                            data.extend(chunk)
                        if response.status_code == 200:
                            payload = json.loads(data)
                            if not payload.get("choices"):
                                raise ValueError("Model response has no choices")
                            if payload.get("usage"):
                                observed.append(payload["usage"])
                    return Reply(response.status_code, content_type, bytes(data),
                                 observed, None, time.monotonic() - started)
    except Exception as exc:
        error = "MODEL_DEADLINE_EXCEEDED" if isinstance(exc, TimeoutError) else "MODEL_TRANSPORT_ERROR"
        payload = json.dumps({"error": {"message": error, "type": error}}).encode()
        return Reply(504 if isinstance(exc, TimeoutError) else 502,
                     "application/json", payload, observed, error,
                     time.monotonic() - started)
