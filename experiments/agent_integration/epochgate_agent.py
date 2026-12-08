"""NEW experimental multi-turn adapter over the native EpochGate Queue.

The repository previously supported frozen managed plans. This module adds
model/tool journaling and deterministic replay; it is not preexisting support.
Unknown tool outcomes are retried against the SAME idempotent business target
as DBOS. Queue ownership is checked before I/O, not atomically at that target.
"""

import argparse
import asyncio
from dataclasses import asdict
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

from pydantic_ai.messages import ModelMessagesTypeAdapter
from pydantic_ai.models.wrapper import WrapperModel

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages/runtime/src"))
from epochgate_runtime.durable import Queue, canonical

from business import Business, PROMPT
from common import LIMITS, make_agent, make_model
from config import redact


def stable(value):
    """Exclude transport timestamps and per-run IDs; retain message contents."""
    if isinstance(value, dict):
        return {key: stable(item) for key, item in value.items()
                if key not in {"timestamp", "run_id", "conversation_id"}}
    if isinstance(value, list):
        return [stable(item) for item in value]
    return value


class Journal:
    def __init__(self, root, queue, lease):
        self.root, self.queue, self.lease = root, queue, lease
        self.index = 0
        self.saved = {row["slot"]: row for row in queue.get("real-agent")["decisions"]
                      if row["kind"] == "operation_result"}
        self.dispatched = {row["slot"]: row for row in queue.get("real-agent")["decisions"]
                           if row["kind"] == "operation_dispatch"}

    def check(self):
        with self.queue.transaction(write=False) as db:
            if not self.queue.owns(db, "real-agent", self.lease["epoch"], self.lease["owner"]):
                raise RuntimeError("Worker no longer owns the Agent lease")

    def record(self, data, finish=None):
        if not self.queue.record("real-agent", self.lease["epoch"], self.lease["owner"], data, finish):
            raise RuntimeError("Lease lost while persisting Agent progress")

    def begin(self, name, arguments):
        self.check()
        slot = self.index
        self.index += 1
        digest = hashlib.sha256(canonical(arguments).encode()).hexdigest()
        pending = self.dispatched.get(slot)
        if pending and (pending["name"] != name or pending["digest"] != digest):
            raise RuntimeError(f"Replay diverged at pending operation {slot}")
        saved = self.saved.get(slot)
        if saved:
            if saved["name"] != name or saved["digest"] != digest:
                raise RuntimeError(f"Replay diverged at operation {slot}")
            self.record({"kind": "operation_replay", "slot": slot, "name": name})
            return slot, digest, saved
        self.record({"kind": "operation_dispatch", "slot": slot, "name": name, "digest": digest})
        return slot, digest, None

    def end(self, slot, digest, name, result):
        self.record({"kind": "operation_result", "slot": slot, "digest": digest,
                     "name": name, "result": result})

    def tool(self, function):
        @wraps(function)
        def call(*args, **kwargs):
            arguments = {"args": args, "kwargs": kwargs}
            slot, digest, saved = self.begin(function.__name__, arguments)
            if saved:
                return saved["result"]
            result = function(*args, **kwargs)
            self.end(slot, digest, function.__name__, result)
            return result
        return call


class JournalModel(WrapperModel):
    _answers_requests_itself = True

    def __init__(self, model, journal):
        super().__init__(model)
        self.journal = journal

    async def request(self, messages, model_settings, model_request_parameters):
        arguments = {
            "messages": stable(json.loads(ModelMessagesTypeAdapter.dump_json(messages))),
            "settings": model_settings,
            "parameters": json.loads(json.dumps(asdict(model_request_parameters), default=str)),
            "model": self.model_name,
        }
        slot, digest, saved = self.journal.begin("model_request", arguments)
        if saved:
            return ModelMessagesTypeAdapter.validate_json(saved["result"])[0]
        response = await self.wrapped.request(messages, model_settings, model_request_parameters)
        self.journal.end(slot, digest, "model_request",
                         ModelMessagesTypeAdapter.dump_json([response]).decode())
        return response


async def execute(args):
    root = args.case.resolve()
    root.mkdir(parents=True, exist_ok=True)
    model = make_model(root)
    business = Business(root)
    queue = Queue(str(root / "epochgate.sqlite"))
    queue.submit({"prompt": PROMPT, "protocol": "paired-agent-v2"}, "real-agent")
    prior = queue.get("real-agent")
    if prior["status"] == "completed":
        result = next(row["result"] for row in reversed(prior["decisions"]) if row["kind"] == "agent_result")
    else:
        owner = f"agent-worker-{os.getpid()}"
        lease = None
        deadline = time.monotonic() + 15
        while lease is None and time.monotonic() < deadline:
            lease = queue.claim(owner, 3)
            if lease is None:
                await asyncio.sleep(0.1)
        if lease is None:
            raise RuntimeError("No expired Agent lease available")
        journal = Journal(root, queue, lease)
        stopped = threading.Event()

        def heartbeat():
            while not stopped.wait(0.5):
                if not queue.heartbeat("real-agent", lease["epoch"], owner, 3):
                    return

        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()
        try:
            agent = make_agent(JournalModel(model, journal), business, root,
                               decorate=journal.tool, pause=args.pause_after_reserve)
            output = await agent.run(PROMPT, usage_limits=LIMITS)
            result = {"reply": output.output, "usage": json.loads(json.dumps(asdict(output.usage), default=str)),
                      "messages_json": output.all_messages_json().decode()}
            journal.record({"kind": "agent_result", "result": result}, finish="completed")
        finally:
            stopped.set()
            thread.join(timeout=2)
    (root / "messages.json").write_text(result["messages_json"])
    (root / "result.json").write_text(json.dumps({
        "reply": result["reply"], "usage": result["usage"], "score": business.score(),
        "real_model": True, "scope": "Independent EpochGate arm with NEW experimental journal adapter",
        "dbos_imported": any(name == "dbos" or name.startswith("dbos.") for name in sys.modules),
        "native_status": queue.get("real-agent")["status"],
        "native_epoch": queue.get("real-agent")["epoch"],
    }, indent=2, default=str))
    print(json.dumps({"score": business.score(), "usage": result["usage"]}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--pause-after-reserve", action="store_true")
    try:
        asyncio.run(execute(parser.parse_args()))
    except Exception as exc:
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise SystemExit(1)
