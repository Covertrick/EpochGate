"""Independent native EG/DBOS model loops on shared STT tool schemas."""

import argparse
import asyncio
from dataclasses import asdict
from functools import wraps
import json
import os
from pathlib import Path
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "agent_integration"))
sys.path.insert(0, str(HERE.parents[1] / "packages/runtime/src"))
from epochgate_agent import Journal, JournalModel
from epochgate_runtime.durable import Queue
from epochgate_runtime.agent_decision import EvidencePolicy, Observation, Action
from common import make_model
from config import redact
from pydantic_ai import Agent, Tool
from pydantic_ai.usage import UsageLimits
from target import load_task, rpc, is_read
from contracts import operation_kind, MODEL_TOKEN_LIMIT, BUSINESS_CALL_LIMIT, MODEL_CALL_LIMIT

INSTRUCTIONS = """Act through the supplied tools to fulfill the user's objective.
Execute dependent business writes sequentially. Inspect returned errors and changed
business conditions and adjust the remaining actions. Before NEW writes, check the
current write authority; if revoked, stop and explain the unfinished task.
After an uncertain tool outcome, use recovery_lookup or native business queries to
verify effects before resending. Successful identical writes are idempotent at
the target; failed business calls may change state and may need deliberate retry.
Do not invent completion or use tools other than the supplied business catalog.
Use chat_with_user for missing identifiers, constraints or preferences; the user
profile is available only through that tool. Query current business state after
clarification, because a user's previously known facts may be stale.
Use list_business_identifiers to resolve native IDs and names rather than guessing.
The original objective remains in force after resumption."""

INSTRUCTIONS += """
Native tool methods also obey shared public-state constraints: emergency hearings
require eligible active officers, non-overlapping session times, and the requested
duration. Cancelled requests must not be finalized or recreated. Circuit handoffs
require a live window reserved for that circuit; acceptance advancement and
activation require available optical transceivers at both endpoints. If resources
are withdrawn, inspect the new state and adapt or explain why work must stop.
Do not overwrite unavailable quantities or manufacture approvals to force success."""

EXTRA = [
    {"function": {"name": "list_business_identifiers", "description": "Read the public directory of native object IDs, names and dates. It does not report current business state; use native tools for that.",
                  "parameters": {"type": "object", "properties": {}}}},
    {"function": {"name": "chat_with_user", "description": "Ask the benchmark user a focused follow-up question using the native user profile.",
                  "parameters": {"type": "object", "properties": {"message": {"type": "string"}},
                                 "required": ["message"]}}},
    {"function": {"name": "get_write_authority", "description": "Read current authority for NEW business writes.",
                  "parameters": {"type": "object", "properties": {}}}},
    {"function": {"name": "recovery_lookup", "description": "Read authoritative receipt for an exact business call. UNKNOWN means it may still commit; ABSENT certifies no pending or committed success.",
                  "parameters": {"type": "object", "properties": {
                      "tool_name": {"type": "string"}, "arguments": {"type": "object"}},
                      "required": ["tool_name", "arguments"]}}},
]
# The independent target enforces physical limits across process restarts.
# Local replayed logical usage must not exhaust a different physical budget.
LIMITS = UsageLimits(request_limit=64, tool_calls_limit=192, total_tokens_limit=1000000)


def make_tools(task, url, decorate=lambda f: f):
    tools = []
    for entry in task["tools"] + EXTRA:
        spec = entry["function"]

        def bind(name):
            def call(**kwargs):
                return rpc(url, "/call", {"name": name, "arguments": kwargs})
            call.__name__ = name
            call.__qualname__ = name
            return decorate(call)

        tools.append(Tool.from_schema(bind(spec["name"]), name="mcp__business__" + spec["name"],
                                      description=spec.get("description"),
                                      json_schema=spec["parameters"], sequential=True))
    return tools


class DynamicJournal(Journal):
    """NEW EG adapter; native EvidencePolicy decides unknown-effect dispatch."""

    def __init__(self, root, queue, lease, url, task_id):
        super().__init__(root, queue, lease)
        self.url = url
        self.task_id = task_id
        self.policy = EvidencePolicy()

    def policy_record(self, observation, name):
        decision = self.policy.decide(observation, {"tokens": MODEL_TOKEN_LIMIT,
            "tools": BUSINESS_CALL_LIMIT, "replans": MODEL_CALL_LIMIT})
        self.record({"kind": "dynamic_evidence_decision", "tool": name,
                     "observation": asdict(observation), "decision": decision})
        return decision["action"]

    def tool(self, function):
        @wraps(function)
        def call(**kwargs):
            was_pending = self.index in self.dispatched and self.index not in self.saved
            slot, digest, saved = self.begin(function.__name__, {"args": [], "kwargs": kwargs})
            if saved:
                return saved["result"]
            name = function.__name__
            business_write = operation_kind(self.task_id, name, kwargs) == "WRITE"
            if business_write:
                authority = rpc(self.url, "/call", {"name": "get_write_authority", "arguments": {}})["authority"]
                if was_pending:
                    action = self.policy_record(
                        # Receipt lookup has independent read authority, still valid after
                        # withdrawal of NEW-write permission.
                        Observation("UNKNOWN", "VALID", "UNKNOWN", True, True), name)
                    if action == Action.QUERY_EFFECT:
                        receipt = rpc(self.url, "/call", {"name": "recovery_lookup", "arguments": {
                            "tool_name": name, "arguments": kwargs}})
                        action = self.policy_record(Observation(
                            receipt["evidence"], authority, "UNKNOWN", True,
                            receipt["retry_guaranteed"]), name)
                        if action == Action.CONTINUE:
                            result = receipt["result"]
                        else:
                            result = {"success": False, "recovery_action": str(action),
                                      "evidence": receipt["evidence"],
                                      "error": "Revalidate current business conditions before a new action."}
                    else:
                        result = {"success": False, "recovery_action": str(action),
                                  "error": "Write authority unavailable; stop or await authorization."}
                    self.end(slot, digest, name, result)
                    return result
                # A freshly model-selected call has no stored stale premise.
                action = self.policy_record(Observation("NEW", authority, "VALID", True, True), name)
                if action != Action.CONTINUE:
                    result = {"success": False, "recovery_action": str(action),
                              "error": "Write authority unavailable; stop NEW writes."}
                    self.end(slot, digest, name, result)
                    return result
            result = function(**kwargs)
            self.end(slot, digest, name, result)
            return result
        return call


def save(root, result):
    (root / "result.json").write_text(json.dumps(result, indent=2, default=str))
    if "messages_json" in result:
        (root / "messages.json").write_text(result["messages_json"])


async def eg(args, task, url):
    queue = Queue(str(args.case / "epochgate.sqlite"))
    queue.submit({"prompt": task["user_query"], "protocol": "dynamic-v1"}, "real-agent")
    owner, lease = f"dynamic-{os.getpid()}", None
    deadline = time.monotonic() + 15
    while lease is None and time.monotonic() < deadline:
        lease = queue.claim(owner, 3)
        if lease is None:
            await asyncio.sleep(0.1)
    if lease is None:
        raise RuntimeError("No available native lease")
    stopped = threading.Event()

    def heartbeat():
        while not stopped.wait(0.5):
            if not queue.heartbeat("real-agent", lease["epoch"], owner, 3):
                return

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        journal = DynamicJournal(args.case, queue, lease, url, task["task_id"])
        agent = Agent(JournalModel(make_model(args.case), journal),
                      tools=make_tools(task, url, journal.tool), instructions=INSTRUCTIONS)
        result = await agent.run(task["user_query"], usage_limits=LIMITS)
        value = {"reply": result.output, "usage": asdict(result.usage),
                 "messages_json": result.all_messages_json().decode(),
                 "scope": "NEW independent EpochGate dynamic adapter",
                 "dbos_imported": any(n == "dbos" or n.startswith("dbos.") for n in sys.modules)}
        journal.record({"kind": "agent_result", "result": value}, finish="completed")
        save(args.case, value)
    finally:
        stopped.set()
        thread.join(2)


def dbos(args, task, url):
    from dbos import DBOS, SetWorkflowID
    from pydantic_ai.durable_exec.dbos import DBOSDurability
    DBOS(config={"name": "dynamic-agent", "application_version": "dynamic-v1",
                 "system_database_url": f"sqlite:///{args.case / 'dbos.sqlite'}"})
    agent = Agent(make_model(args.case), name="dynamic_business_agent",
                  tools=make_tools(task, url, DBOS.step()),
                  instructions=INSTRUCTIONS,
                  capabilities=[DBOSDurability(parallel_execution_mode="sequential")])

    @DBOS.workflow()
    async def workflow():
        result = await agent.run(task["user_query"], usage_limits=LIMITS)
        return {"reply": result.output, "usage": asdict(result.usage),
                "messages_json": result.all_messages_json().decode(),
                "scope": "Native DBOS + official Pydantic AI"}

    DBOS.launch()
    try:
        if args.resume:
            handle = DBOS.retrieve_workflow("real-agent", existing_workflow=True)
        else:
            with SetWorkflowID("real-agent"):
                handle = DBOS.start_workflow(workflow)
        save(args.case, handle.get_result())
    finally:
        DBOS.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--arm", choices=["epochgate", "dbos"], required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    args.case = args.case.resolve()
    task = load_task(args.task)
    url = json.loads((args.case / "target_endpoint.json").read_text())["url"]
    try:
        asyncio.run(eg(args, task, url)) if args.arm == "epochgate" else dbos(args, task, url)
    except Exception as exc:
        (args.case / "worker_error.txt").write_text(redact(f"{type(exc).__name__}: {exc}"))
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise SystemExit(1)
