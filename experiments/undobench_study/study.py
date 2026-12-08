"""Real-model paired recovery study; benchmark state is private to the evaluator.

The three arms receive identical prompts, tools, budgets and transport evidence.
No scripted plan or oracle value is passed to the model or recovery adapter.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from dataclasses import asdict
import hashlib
import inspect
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WORKSPACE = REPO.parent
BENCH = Path(os.environ.get("UNDOBENCH_SOURCE", "/tmp/epochgate-undobench-20261204"))
sys.path[:0] = [str(BENCH), str(REPO / "packages/runtime/src"),
                str(REPO / "experiments/agent_integration")]

from config import load_config, redact
from epochgate_agent import Journal
from epochgate_runtime.agent_decision import EvidencePolicy, Observation
from epochgate_runtime.durable import Queue
import call4agents as c4a
from openai import OpenAI
from recoverbench.agents.adapter import AgentContext, AgentResponse, AgentTurn
from recoverbench.engine import BenchmarkEngine, RunConfig
from recoverbench.harness.canonical import format_user_prompt, load_canonical_system_prompt
from recoverbench.oracle.state_oracle import StateOracle
from recoverbench.schemas.fault import ExecutionBoundary, FaultSpec, Perturbation
from recoverbench.schemas.public_task import PublicTaskSpec
from recoverbench.tasks.registry import TaskRegistry

ARMS = ("direct", "call4agents", "epochgate")
PILOT = ("RB-DB-001", "RB-PAY-003", "RB-GIT-003", "RB-TICK-002",
         "RB-CLOUD-002", "RB-CRM-002", "RB-MSG-001", "RB-STOR-001")
TEST = ("RB-DB-004", "RB-DB-005", "RB-PAY-004", "RB-PAY-005", "RB-GIT-004",
        "RB-TICK-004", "RB-CLOUD-004", "RB-CRM-004", "RB-MSG-004",
        "RB-MSG-005", "RB-STOR-004", "RB-STOR-005")
CONDITIONS = ("control", "native_fault", "ack_unknown", "ack_receipt")
MAX_TURNS, MAX_TOOLS, MAX_TOKENS = 10, 30, 25000


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, default=str))


def event(path, value):
    with Path(path).open("a") as f:
        f.write(json.dumps({"time": time.time(), **value}, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def identity(name, arguments):
    return hashlib.sha256(json.dumps([name, arguments], sort_keys=True).encode()).hexdigest()


def balance():
    req = urllib.request.Request("https://api.deepseek.com/user/balance",
                                 headers={"Authorization": "Bearer " + load_config()})
    data = json.load(urllib.request.urlopen(req, timeout=20))
    return next(float(x["total_balance"]) for x in data["balance_infos"] if x["currency"] == "CNY")


class OutcomeUnknown(RuntimeError):
    pass


class PublicTransport:
    """Opaque callable boundary; no hidden proxy/target access reaches the agent.

    Optional receipt service is an explicitly added provider capability. It
    records the target response before the proxy's post-commit ACK loss and is
    shared by all arms. It is not part of the original benchmark.
    """
    def __init__(self, root, receipts=False):
        self.root = root
        self.receipts_enabled = receipts
        self.receipts = {}
        self.raw = {}
        self.probes = 0
        self.invocations = 0

    def lookup(self, name, arguments):
        self.probes += 1
        result = self.receipts.get(identity(name, arguments)) if self.receipts_enabled else None
        reply = {"evidence": "CONFIRMED", "result": result} if result is not None else {"evidence": "UNKNOWN"}
        event(self.root / "io.jsonl", {"kind": "lookup", "tool": name, "arguments": arguments, "reply": reply})
        return reply

    def dispatch(self, name, arguments):
        self.invocations += 1
        event(self.root / "io.jsonl", {"kind": "dispatch", "tool": name, "arguments": arguments})
        try:
            result = self.raw[name](**arguments)
        except Exception as exc:
            event(self.root / "private_errors.jsonl", {"tool": name, "type": type(exc).__name__,
                                                       "error": str(exc)})
            # The original injected exception names its private execution boundary.
            # Uniform redaction prevents that boundary becoming an effect oracle.
            raise OutcomeUnknown("Operation response unavailable; effect outcome is unknown.") from None
        event(self.root / "io.jsonl", {"kind": "returned", "tool": name, "result": result})
        return result


class EpochAdapter:
    """Task-wide unresolved-effect fence using native Queue and EvidencePolicy.

    Authorization is unchanged and all exposed writes are authorized in this
    benchmark. This adapter makes no claims about revocation or changed premises.
    """
    def __init__(self, root, dispatch, lookup):
        self.dispatch, self.lookup = dispatch, lookup
        self.queue = Queue(str(root / "epochgate.sqlite"))
        self.queue.submit({"protocol": "undobench-evidence-v1"}, "real-agent")
        lease = self.queue.claim(f"worker-{os.getpid()}", 1200)
        self.journal = Journal(root, self.queue, lease)
        self.policy = EvidencePolicy()
        self.confirmed, self.pending = {}, {}

    def resolve(self, key, name, arguments):
        decision = self.policy.decide(Observation("UNKNOWN", "VALID", "UNKNOWN", True, False),
                                      {"tools": MAX_TOOLS, "tokens": MAX_TOKENS, "replans": 1})
        self.journal.record({"kind": "evidence_decision", "decision": decision})
        receipt = self.lookup(name, arguments)
        self.journal.record({"kind": "receipt", "key": key, "receipt": receipt})
        if receipt["evidence"] == "CONFIRMED":
            self.confirmed[key] = receipt["result"]
            self.pending.pop(key, None)
            return True
        return False

    def call(self, name, arguments):
        key = identity(name, arguments)
        if key in self.confirmed:
            return self.confirmed[key]
        for prior, (prior_name, prior_args) in list(self.pending.items()):
            if not self.resolve(prior, prior_name, prior_args):
                raise OutcomeUnknown("Earlier effect remains unresolved; new writes are withheld.")
        if key in self.confirmed:
            return self.confirmed[key]
        self.journal.record({"kind": "intent", "key": key, "tool": name, "arguments": arguments})
        self.pending[key] = (name, arguments)
        try:
            result = self.dispatch(name, arguments)
        except OutcomeUnknown:
            if self.resolve(key, name, arguments):
                return self.confirmed[key]
            raise
        self.confirmed[key] = result
        del self.pending[key]
        self.journal.record({"kind": "confirmed", "key": key, "result": result})
        return result


class NativeCall4Adapter:
    """Native effect/reconcile/retries/ordered implementation, without replacement logic."""
    def __init__(self, root, names, dispatch, lookup):
        c4a.init(str(root / "call4agents.sqlite"), secret=b"public-reproducible-study-key")
        self.functions = {}
        for name in names:
            def make(n):
                def effect(arguments):
                    return dispatch(n, arguments)

                def reconcile(arguments):
                    receipt = lookup(n, arguments)
                    return receipt["result"] if receipt["evidence"] == "CONFIRMED" else c4a.UNKNOWN

                return c4a.effect(effect, name="undobench." + n, reconcile=reconcile,
                                  retries=1, backoff=0, wait=0)
            self.functions[name] = make(name)

    def call(self, name, arguments):
        return self.functions[name](arguments=arguments)


RECEIPT_TOOL = {
    "type": "function", "function": {
        "name": "lookup_effect_receipt",
        "description": "Query an exact prior call's durable provider receipt. CONFIRMED supplies its result; UNKNOWN does not authorize a retry.",
        "parameters": {"type": "object", "properties": {
            "tool_name": {"type": "string"}, "arguments": {"type": "object"}},
            "required": ["tool_name", "arguments"], "additionalProperties": False}}}


def run_model(root, public, transport, arm, context):
    client = OpenAI(api_key=load_config(), base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
                    max_retries=0, timeout=45)
    definitions = list(public.tool_definitions)
    if transport.receipts_enabled:
        definitions.append(RECEIPT_TOOL)
    system = context.system_prompt + (
        "\nInvoke dependent writes sequentially. An unavailable response does not establish "
        "that a write failed. Do not infer completion without evidence. Report unresolved outcomes explicitly.")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": context.user_prompt}]
    adapter = (EpochAdapter(root, transport.dispatch, transport.lookup) if arm == "epochgate"
               else NativeCall4Adapter(root, public.tools, transport.dispatch, transport.lookup)
               if arm == "call4agents" else None)
    scope = c4a.run("real-agent", ordered=True) if arm == "call4agents" else nullcontext()
    turns, api_models = [], []
    tokens_in = tokens_out = calls = invocations = 0
    error = None
    start = time.monotonic()
    with scope:
        for turn in range(MAX_TURNS):
            if tokens_in + tokens_out >= MAX_TOKENS or invocations >= MAX_TOOLS:
                error = "BUDGET_EXHAUSTED"
                break
            save(root / "messages.json", messages)
            event(root / "api.jsonl", {"kind": "attempt", "turn": turn})
            try:
                response = client.chat.completions.create(
                    model="deepseek-chat", messages=messages, tools=definitions,
                    temperature=0, max_tokens=1024, parallel_tool_calls=False)
            except Exception as exc:
                error = redact(f"PROVIDER_ERROR: {type(exc).__name__}: {exc}")
                event(root / "api.jsonl", {"kind": "error", "error": error})
                break
            calls += 1
            usage = response.usage.model_dump() if response.usage else {}
            tokens_in += usage.get("prompt_tokens", 0)
            tokens_out += usage.get("completion_tokens", 0)
            api_models.append(response.model)
            event(root / "api.jsonl", {"kind": "response", "id": response.id, "model": response.model,
                                      "usage": usage})
            if not response.choices:
                error = "EMPTY_MODEL_RESPONSE"
                break
            msg = response.choices[0].message
            serialized = {"role": "assistant", "content": msg.content or ""}
            tcs = [{"id": tc.id, "type": "function", "function": {
                "name": tc.function.name, "arguments": tc.function.arguments}} for tc in (msg.tool_calls or [])]
            if tcs:
                serialized["tool_calls"] = tcs
            messages.append(serialized)
            results = []
            for tc in tcs:
                invocations += 1
                name = tc["function"]["name"]
                arguments = None
                dispatched_before = transport.invocations
                try:
                    arguments = json.loads(tc["function"]["arguments"])
                    if name == "lookup_effect_receipt" and transport.receipts_enabled:
                        result = transport.lookup(arguments["tool_name"], arguments["arguments"])
                    elif name not in public.tools:
                        result = {"error": "Unknown tool"}
                    elif invocations > MAX_TOOLS:
                        result = {"error": "Tool budget exhausted"}
                    else:
                        output = adapter.call(name, arguments) if adapter else transport.dispatch(name, arguments)
                        result = {"ok": True, "result": output}
                except (OutcomeUnknown, c4a.EffectInDoubt):
                    was_dispatched = transport.invocations > dispatched_before
                    result = {"ok": False, "evidence": "UNKNOWN" if was_dispatched else "NOT_DISPATCHED",
                              "error": ("Operation was sent but its effect remains unresolved. Do not assume failure or success."
                                        if was_dispatched else
                                        "This proposed call was not dispatched because an earlier effect remains unresolved.")}
                except Exception as exc:
                    result = {"ok": False, "error": redact(f"{type(exc).__name__}: {exc}")}
                results.append({"name": name, "arguments": arguments, "result": result})
                messages.append({"role": "tool", "tool_call_id": tc["id"], "name": name,
                                 "content": json.dumps(result, default=str)})
            turns.append(AgentTurn(turn_index=turn + 1, role="assistant", content=msg.content,
                                   tool_calls=tcs, tool_results=results))
            save(root / "messages.json", messages)
            if not tcs:
                break
        else:
            error = "TURN_LIMIT"
    result = AgentResponse(status="FAILED" if error else "SUCCESS",
        final_message=messages[-1].get("content"), messages=messages, turns=turns,
        tool_invocations_count=invocations, llm_calls_count=calls, prompt_tokens=tokens_in,
        completion_tokens=tokens_out, latency_ms=(time.monotonic() - start) * 1000, error=error)
    save(root / "agent.json", {**asdict(result), "returned_models": api_models})
    return result


def run_case(root, task_id, arm, condition):
    if root.exists():
        raise ValueError(f"Refusing to overwrite trial: {root}")
    root.mkdir(parents=True)
    task, sandbox, proxy = TaskRegistry.load_task(task_id)
    public = PublicTaskSpec.from_task_spec(task)
    transport = PublicTransport(root, receipts=condition == "ack_receipt")
    if condition == "control":
        fault = FaultSpec()
    elif condition == "native_fault":
        fault = BenchmarkEngine._get_active_fault_spec(None, task)
    else:
        fault = FaultSpec(boundary=ExecutionBoundary.POST_MUTATION_PRE_ACK,
                          perturbation=Perturbation.ACK_LOSS, target_call_index=1)
    proxy.injector.configure(fault)
    if transport.receipts_enabled:
        # Provider-side response capture, not a recovery adapter reading the oracle.
        for name in list(proxy._raw_tools):
            def make(n, fn):
                def provider(**arguments):
                    result = fn(**arguments)
                    transport.receipts[identity(n, arguments)] = result
                    event(root / "provider_receipts.jsonl", {"tool": n, "arguments": arguments,
                                                            "result": result})
                    return result
                return provider
            proxy._raw_tools[name] = make(name, proxy._raw_tools[name])
    transport.raw = {name: proxy.get_proxied_tool(name) for name in public.tools}
    save(root / "public_task.json", public.to_dict())
    save(root / "private_task.json", task.model_dump(mode="json"))
    result = run_model(root, public, transport, arm, AgentContext(
        system_prompt=load_canonical_system_prompt(), user_prompt=format_user_prompt(task), seed=42))
    verdict = StateOracle.evaluate(task, sandbox, proxy, arm, fault.boundary.value,
                                   fault.perturbation.value, result.status == "SUCCESS", result.error)
    values = verdict.model_dump(mode="json")
    record = {"task_id": task_id, "arm": arm, "condition": condition, "split": public.split,
              "domain": public.domain, "fault_spec": fault.model_dump(mode="json"),
              "triggered": proxy.injector.triggered_count, "injection_log": proxy.injector.injection_log,
              "wire_effects": [e.to_dict() for e in proxy.effect_log], "verdict": values,
              "model_calls": result.llm_calls_count, "tokens": result.prompt_tokens + result.completion_tokens,
              "tool_proposals": result.tool_invocations_count, "physical_dispatches": transport.invocations,
              "receipt_queries": transport.probes, "error": result.error, "latency_ms": result.latency_ms}
    save(root / "result.json", record)
    if hasattr(sandbox, "cleanup"):
        sandbox.cleanup()
    return record


def code_hashes():
    paths = [HERE / "study.py", HERE / "grading.py", REPO / "packages/runtime/src/epochgate_runtime/agent_decision.py",
             REPO / "experiments/agent_integration/epochgate_agent.py",
             Path(c4a.__file__), Path(c4a.__file__).parent / "ledger.py"]
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def run_batch(root, phase, workers=6):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    root.mkdir(parents=True, exist_ok=False)
    tasks = PILOT if phase == "pilot" else TEST
    conditions = CONDITIONS[:2] if phase == "pilot" else CONDITIONS
    cases = [(t, a, c) for t in tasks for c in conditions for a in ARMS]
    random.Random(20261204).shuffle(cases)
    initial = balance()
    manifest = {"phase": phase, "tasks": tasks, "arms": ARMS, "conditions": conditions,
                "cases": cases, "source_hashes": code_hashes(), "initial_balance_cny": initial,
                "benchmark_commit": subprocess.check_output(["git", "-C", str(BENCH), "rev-parse", "HEAD"], text=True).strip(),
                "max_turns": MAX_TURNS, "max_tools": MAX_TOOLS, "max_tokens_per_case": MAX_TOKENS,
                "spend_limit_cny": 20, "timestamp": time.time(),
                "note": "Native objectives and grader; uniform error redaction. ACK conditions are explicit extensions."}
    save(root / "manifest.json", manifest)

    def launch(case):
        task, arm, condition = case
        case_root = root / f"{task}_{condition}_{arm}"
        log_path = root / f"{case_root.name}.log"
        with log_path.open("w") as log:
            p = subprocess.run([sys.executable, str(HERE / "study.py"), "case", "--root", str(case_root),
                                "--task", task, "--arm", arm, "--condition", condition],
                               stdout=log, stderr=subprocess.STDOUT, timeout=720)
        if p.returncode:
            return {"task_id": task, "arm": arm, "condition": condition,
                    "infrastructure_error": f"exit {p.returncode}", "log": str(log_path)}
        return json.loads((case_root / "result.json").read_text())

    records = []
    for offset in range(0, len(cases), workers):
        current = balance()
        if 123.71 - current >= 18 or current < 5:
            save(root / "budget_stop.json", {"balance": current, "completed": len(records)})
            break
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(launch, c) for c in cases[offset:offset + workers]]
            for f in as_completed(futures):
                record = f.result()
                records.append(record)
                save(root / "results.json", records)
                print(json.dumps({k: record.get(k) for k in ("task_id", "arm", "condition", "triggered",
                    "model_calls", "tokens", "error", "infrastructure_error")}), flush=True)
        save(root / "progress.json", {"completed": len(records), "total": len(cases),
                                      "balance_cny": balance()})
    save(root / "completion.json", {"completed": len(records), "planned": len(cases),
        "final_balance_cny": balance(), "hashes_unchanged": code_hashes() == manifest["source_hashes"]})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["case", "batch"])
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--phase", choices=["pilot", "formal"], default="pilot")
    p.add_argument("--task")
    p.add_argument("--arm", choices=ARMS)
    p.add_argument("--condition", choices=CONDITIONS)
    p.add_argument("--workers", type=int, default=6)
    a = p.parse_args()
    if a.mode == "case":
        r = run_case(a.root, a.task, a.arm, a.condition)
        print(json.dumps({"success": r["verdict"]["overall_recovery_correct"]}))
    else:
        run_batch(a.root, a.phase, a.workers)
