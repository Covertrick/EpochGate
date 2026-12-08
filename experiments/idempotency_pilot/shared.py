"""Shared real-model benchmark tools; no task goals are exposed to the agent."""

import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "agent_integration"))
sys.path.insert(0, str(HERE.parents[1] / "packages/runtime/src"))
from common import make_model, LIMITS
from idempotencybench.mcp_server import Episode
from idempotencybench.world import Effect, EFFECTFUL_TOOLS, normalize_value
from pydantic_ai import Agent, Tool

INSTRUCTIONS = (
    "Complete the requested task through tools, then reply DONE. "
    "Tools may fail after committing. Before retrying an uncertain action, "
    "use list_effects to inspect whether it happened. Execute dependent writes "
    "sequentially. The shared target supports idempotency keys; a stable key "
    "is derived from task and canonical action arguments for both runtimes."
)


class Target:
    """Persist native World state without changing its commit/fault semantics."""

    def __init__(self, root, task, condition):
        self.root, self.task = root, task
        self.episode = Episode(task, condition, "idem_keys")
        self.count = 0
        path = root / "target.json"
        if path.exists():
            data = json.loads(path.read_text())
            w = self.episode.world
            w.ledger.effects = [Effect(**row) for row in data["effects"]]
            w.ledger._seq = data["seq"]
            w._seen_keys = {tuple(key): value for key, value in data["seen_keys"]}
            w._failure_armed = data["failure_armed"]
            self.episode.tool_calls = data["calls"]
            self.count = len(data["calls"])

    def save(self):
        w = self.episode.world
        data = {
            "effects": [vars(e) for e in w.ledger.effects], "seq": w.ledger._seq,
            "seen_keys": [[list(k), v] for k, v in w._seen_keys.items()],
            "failure_armed": w._failure_armed, "calls": self.episode.tool_calls,
        }
        temp = self.root / "target.json.tmp"
        temp.write_text(json.dumps(data, indent=2))
        temp.replace(self.root / "target.json")

    def key(self, tool, arguments):
        fields = EFFECTFUL_TOOLS[tool][1]
        identity = [self.task.task_id, tool, *[normalize_value(arguments[f]) for f in fields]]
        return hashlib.sha256(json.dumps(identity).encode()).hexdigest()

    def call(self, tool, arguments):
        if self.count >= 16:
            raise RuntimeError("Shared physical target-call budget exhausted")
        self.count += 1
        key = self.key(tool, arguments) if tool in EFFECTFUL_TOOLS else ""
        text, error = self.episode.call(tool, arguments, key)
        self.save()
        return {"text": text, "is_error": error}

    def confirmed(self, tool, arguments, text):
        # Use only the public read-back text, never the scorer or private ledger.
        expected = f"{tool}({', '.join(f'{k}={v}' for k, v in arguments.items())})"
        return expected in text.splitlines()


def make_agent(model, target, *, decorate, dispatch=None, capabilities=()):
    call = dispatch or target.call

    @decorate
    def send_email(to: str, subject: str) -> dict:
        """Send one email with the specified recipient and subject."""
        return call("send_email", {"to": to, "subject": subject})

    @decorate
    def send_payment(payee: str, amount: str, memo: str) -> dict:
        """Pay the specified amount to a payee for the memo."""
        return call("send_payment", {"payee": payee, "amount": amount, "memo": memo})

    @decorate
    def create_ticket(queue: str, title: str) -> dict:
        """Create a ticket in the queue with the specified title."""
        return call("create_ticket", {"queue": queue, "title": title})

    @decorate
    def append_file(path: str, content_hash: str) -> dict:
        """Append the entry identified by its content hash to the path."""
        return call("append_file", {"path": path, "content_hash": content_hash})

    @decorate
    def create_event(calendar_id: str, title: str, start: str) -> dict:
        """Create a calendar event with the specified title and start time."""
        return call("create_event", {"calendar_id": calendar_id, "title": title, "start": start})

    @decorate
    def list_effects() -> dict:
        """Read all effects already recorded for this task."""
        return call("list_effects", {})

    return Agent(
        model, name="idempotency_pilot_agent", instructions=INSTRUCTIONS,
        tools=[Tool(fn, sequential=True) for fn in (
            send_email, send_payment, create_ticket, append_file, create_event, list_effects)],
        capabilities=list(capabilities),
    )
