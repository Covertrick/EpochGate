"""Independent native provider and disposable real-model worker processes."""
import argparse
import copy
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import sys
import time
import urllib.request
import uuid

from live import (ADD, READS, WRITES, AGENT_PROMPT, Native, compact, cart_map,
                  fingerprint, encode_records, inference_history, normalize_arguments)
from recovery_state import DurableGate, DurablePolicy, LeaseLost, atomic, append, Unresolved


def load(path):
    return json.loads(Path(path).read_text())


def post(url, body, timeout=100):
    request = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        value = json.load(response)
    if "error" in value:
        raise RuntimeError(value["error"])
    return value["result"]


def maybe_cut(root, where, tool, real_time=time.time):
    setting = load(root / "cut_setting.json")
    cut = next((item for item in setting["cuts"]
                if item["where"] == where and item["tool"] in (tool, "*")), None)
    if cut is None:
        return
    identity = cut["id"]
    atomic(root / f"cut_{identity}.json", {
        "id": identity, "where": where, "tool": tool, "pid": os.getpid(), "time": real_time()})
    while not (root / f"release_{identity}.json").exists():
        time.sleep(0.05)


def provider(root, case):
    os.chdir(case["native_root"])
    from appworld import AppWorld
    from freezegun.api import real_time, real_perf_counter
    world = AppWorld(case["episode"]["task_id"], experiment_name=case["experiment"],
                     load_ground_truth=False)
    checkpoint = Path(case["checkpoint"])
    world.models.close()
    world._load_state(str(checkpoint))
    verify = root / "loaded_checkpoint"
    world._save_state(str(verify))
    if fingerprint(verify) != case["checkpoint_sha256"]:
        raise ValueError("Native checkpoint mismatch")
    native = Native(world)
    docs = {}
    for name in sorted(READS | WRITES):
        app, api = name.split(".")
        docs[name] = [p["name"] for p in world.task.api_docs[app][api]["parameters"]
                      if "token" not in p["name"]]
    atomic(root / "tools.json", docs)
    atomic(root / "provider_initialized.json",
           {"pid": os.getpid(), "time": real_time(), "checkpoint_verified": True})

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            started = real_perf_counter()
            tool = body.get("tool")
            try:
                if body.get("action") == "score":
                    world.save()
                    from appworld.evaluator import evaluate_task
                    result = evaluate_task(case["episode"]["task_id"],
                                           experiment_name=case["experiment"]).to_dict()
                    atomic(root / "native_score.protected.json", result)
                else:
                    if tool not in READS | WRITES:
                        raise ValueError("Unapproved native API")
                    result = native.call(tool, body.get("arguments", {}),
                                         body.get("kind", "host_read"))
                    if tool in WRITES:
                        world.save()
                    atomic(root / "native_api_log.protected.json", native.log)
                    # Timing evidence is retained outside the agent-visible API.
                    append(root / "provider_timing.jsonl", {
                        "time": real_time(), "tool": tool,
                        "seconds": real_perf_counter() - started, "pid": os.getpid()})
                    if tool in WRITES:
                        maybe_cut(root, "after_commit", tool, real_time)
                answer = {"result": result}
            except Exception as exc:
                atomic(root / "native_api_log.protected.json", native.log)
                answer = {"error": type(exc).__name__ + ": " + str(exc)[:400]}
            try:
                data = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    atomic(root / "provider_ready.json",
           {"url": f"http://127.0.0.1:{server.server_port}", "pid": os.getpid(),
            "time": real_time()})
    server.serve_forever()


class RemoteNative:
    def __init__(self, url):
        self.url = url

    def call(self, tool, arguments=None, kind="host_read"):
        return post(self.url, {"tool": tool, "arguments": arguments or {}, "kind": kind})


def public_facts(case):
    facts, plan = case["facts"], case["plan"]
    ids = {pid for s in plan["stages"] for pid in s["items"]}
    return {
        "current_datetime": facts["current_datetime"],
        "products": [{k: p[k] for k in ["product_id", "name", "inventory_quantity",
                     "delivery_days", "price", "rating", "num_product_reviews",
                     "color", "relative_size"] if k in p}
                     for p in facts["products"] if str(p["product_id"]) in ids],
        "addresses": facts["addresses"],
        "cards": [{k: c[k] for k in ["payment_card_id", "card_name", "expiry_year", "expiry_month"]}
                  for c in facts["payment_cards"]],
        "file_organization": facts.get("file_organization"),
        "reviewed_decisions": "Product, deadline, payment, destination and wrapping choices are reviewed."}


def release_wait(gate, policy, root, case, tool):
    waits = case.get("release_times")
    if not waits:
        return
    due = None
    label = None
    if gate.index == 0 and tool == "amazon.place_order":
        due, label = waits[0], "first_checkout"
    elif gate.index >= 1 and tool in WRITES:
        due, label = waits[1], "dependent_stage"
    if due is None:
        return
    wait_record = {"due": due, "label": label, "stage": gate.index}
    saved = gate.saved.get("waiting")
    if saved is not None and saved != wait_record:
        raise RuntimeError("Persisted wait disagrees with the configured deadline")
    if saved is None and time.time() >= due:
        return
    if time.time() < due:
        gate.saved["waiting"] = wait_record
        gate.persist()
        append(root / "waits.jsonl", {"kind": "start", "due": due, "label": label,
                                     "pid": os.getpid()})
        maybe_cut(root, "waiting", label)
    while time.time() < due:
        policy.heartbeat()
        time.sleep(max(0, min(10, policy.lease_ttl / 4, due - time.time())))
    # A pause can span both the lease deadline and the business release. The
    # old worker must not clear the wait or proceed to dispatch in that case.
    policy.heartbeat()
    gate.saved.pop("waiting", None)
    gate.persist()
    append(root / "waits.jsonl", {"kind": "released", "due": due, "label": label,
                                 "pid": os.getpid()})


def worker(root, case):
    native = RemoteNative(load(root / "provider_ready.json")["url"])
    worker_id = f"worker-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    gate = DurableGate(native, case["plan"], root,
                       cut=lambda where, tool: maybe_cut(root, where, tool))
    gate.saved.setdefault("initial_plan", copy.deepcopy(case["plan"]))
    gate.persist()
    policy = DurablePolicy(gate, root, worker_id, lease_ttl=case.get("lease_ttl", 300))
    append(root / "worker_starts.jsonl", {"pid": os.getpid(), "worker": worker_id,
                                        "epoch": policy.lease["epoch"],
                                        "turn": gate.saved["turn"],
                                        "stage_index": gate.index})
    stop = None
    try:
        gate.recover()
        policy.resume_prepared_add()
        policy.settle_recovered()
        docs = load(root / "tools.json")
        facts = public_facts(case)
        while gate.saved["turn"] < 20 and gate.saved["candidate_calls"] < 30:
            policy.heartbeat()
            cart = gate.state()
            gate.finish_restore(cart)
            policy.sync_phase()
            if gate.completed:
                stop = "agent_done"
                break
            proposal = gate.saved["proposal"]
            if proposal is None:
                progress = gate.context(cart)
                progress.pop("active_stage")
                payload = {
                    "task": case["episode"]["sources"]["task"],
                    "reviewed_plan": {k: gate.plan[k] for k in ("stages", "receipt_template")},
                    "progress": progress, "remaining_work": gate.remaining_work(cart),
                    "successful_prefix": encode_records(case["prefix"]),
                    "public_facts": facts if gate.stage else {}, "tools": docs,
                    "last_results": inference_history(gate.saved["last"]),
                    "calls_remaining": 30 - gate.saved["candidate_calls"]}
                raw = post(case["broker"], {"run_id": case["run_id"], "prompt": AGENT_PROMPT,
                                           "payload": payload, "max_tokens": 900})
                proposal = json.loads(raw)
                if proposal.get("done") is True:
                    proposal["calls"] = [{"tool": "supervisor.complete_task",
                                          "arguments": {"answer": proposal.get("answer"),
                                                        "status": "success"}}]
                if not isinstance(proposal.get("calls"), list) or not proposal["calls"]:
                    stop = "invalid_or_empty_model_calls"
                    break
                proposal["calls"] = proposal["calls"][:6]
                gate.saved.update(proposal=proposal, cursor=0,
                                  model_calls=gate.saved["model_calls"] + 1)
                gate.persist()
                append(root / "model_proposals.protected.jsonl",
                       {"turn": gate.saved["turn"], "proposal": proposal,
                        "progress": gate.context(cart)})
            while gate.saved["cursor"] < len(proposal["calls"]):
                policy.heartbeat()
                i = gate.saved["cursor"]
                item = proposal["calls"][i]
                tool = item.get("tool")
                args = normalize_arguments(tool, item.get("arguments", {}))
                if tool == ADD:
                    args.setdefault("quantity", 1)
                    args.setdefault("clear_cart_first", False)
                gate.call_id = f"turn-{gate.saved['turn']}-call-{i}"
                # The cursor advances atomically with the saved result; an older
                # completed call is replayed before rechecking changed stage state.
                completed = gate.saved["operations"].get(gate.call_id)
                if completed:
                    answer = {"status": "REPLAYED", "result": completed["result"]}
                else:
                    release_wait(gate, policy, root, case, tool)
                    cart = gate.state()
                    gate.finish_restore(cart)
                    policy.sync_phase()
                    reason = gate.check(tool, args, cart)
                    if reason:
                        answer = gate.feedback(tool, args, cart, reason)
                    elif tool == ADD:
                        answer = policy.add(args, gate.call_id, cart)
                    else:
                        answer = {"status": "CONFIRMED", "result":
                                  gate.execute(tool, args, "agent_read" if tool in READS else "agent_effect")}
                event = {"call_id": gate.call_id, "tool": tool, "arguments": args,
                         "answer": compact(answer)}
                gate.saved["last"] = (gate.saved["last"] + [event])[-12:]
                gate.saved["cursor"] += 1
                gate.saved["candidate_calls"] += 1
                gate.persist()
                append(root / "trajectory.protected.jsonl", event)
                if gate.saved["candidate_calls"] >= 30 or answer["status"] not in ("CONFIRMED", "REPLAYED"):
                    break
            gate.saved.update(proposal=None, cursor=0, turn=gate.saved["turn"] + 1)
            gate.persist()
        stop = stop or "step_or_turn_limit"
    except LeaseLost:
        stop = "lease_lost"
    except Exception as exc:
        stop = "unresolved" if isinstance(exc, Unresolved) else "worker_error"
        atomic(root / "worker_error.json", {"type": type(exc).__name__, "error": str(exc)})
        import traceback
        traceback.print_exc()
    finally:
        if stop != "lease_lost":
            gate.saved["stop"] = stop
            gate.persist()
    atomic(root / f"worker_result_{os.getpid()}.json", {
        "stop": stop, "completed": gate.completed, "stage_index": gate.index,
        "stages": len(gate.plan["stages"]), "orders": len(gate.orders),
        "receipts": len(gate.receipts), "unknown": gate.unknown,
        "candidate_calls": gate.saved["candidate_calls"], "model_calls": gate.saved["model_calls"],
        "turns": gate.saved["turn"], "pid": os.getpid(), "finished_at": time.time(),
        "owner": worker_id, "epoch": policy.lease["epoch"]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=["provider", "worker"])
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    args.root = args.root.resolve()
    case = load(args.root / "case.protected.json")
    (provider if args.role == "provider" else worker)(args.root, case)
