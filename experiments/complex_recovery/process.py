"""Independent native provider and disposable model-directed workers."""
import argparse
import csv
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import io
import os
from pathlib import Path
import sys
import time

from common import (TOOLS, READS, WRITES, PROMPT, Native, Remote, DurableEffects,
                    Queue, Unresolved, compact, encode_texts, atomic, append, post, fingerprint)


def load(path):
    return json.loads(Path(path).read_text())


def cut(root, where, tool, args, clock=time.time):
    setting = load(root / "cut_setting.json")
    for item in setting["cuts"]:
        if item["where"] == where and item["tool"] == tool:
            atomic(root / f"cut_{item['id']}.protected.json",
                   {**item, "pid": os.getpid(), "time": clock(), "arguments": args})
            while not (root / f"release_{item['id']}.json").exists():
                time.sleep(0.05)
            return


def provider(root, case):
    os.chdir(case["native_root"])
    from appworld import AppWorld
    from freezegun.api import real_time
    world = AppWorld(case["task_id"], experiment_name=case["experiment"],
                     load_ground_truth=False)
    native = Native(world)
    if case.get("resume_checkpoint"):
        world.models.close()
        world._load_state(case["resume_checkpoint"])
        native.log = load(case["resume_api_log"])
    checkpoint = root / "initial_checkpoint"
    world._save_state(str(checkpoint))
    atomic(root / "initial_checkpoint_sha256.json", fingerprint(checkpoint))
    docs = {}
    for name in TOOLS:
        app, api = name.split(".")
        d = world.task.api_docs[app][api]
        docs[name] = {"description": d["description"], "parameters": [
            {k: p[k] for k in ("name", "type", "required", "default", "constraints", "description")}
            for p in d["parameters"] if "token" not in p["name"]]}
    atomic(root / "task.protected.json",
           {"instruction": world.task.instruction, "tools": docs})

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                if body.get("action") == "score":
                    world.save()
                    from appworld.evaluator import evaluate_task
                    result = evaluate_task(case["task_id"], experiment_name=case["experiment"]).to_dict()
                    atomic(root / "native_score.protected.json", result)
                    final = root / "final_checkpoint"
                    world._save_state(str(final))
                    atomic(root / "final_checkpoint_sha256.json", fingerprint(final))
                else:
                    tool = body["tool"]
                    if tool not in TOOLS | {"file_system.move_file"}:
                        raise ValueError("Unapproved native API")
                    result = native.call(tool, body.get("arguments", {}),
                                         body.get("kind", "host_read"))
                    if tool in WRITES or tool == "file_system.move_file":
                        world.save()
                    atomic(root / "native_api_log.protected.json", native.log)
                    if body.get("kind") == "agent_effect" and tool in WRITES:
                        cut(root, "after_commit", tool, body.get("arguments", {}), real_time)
                answer = {"result": result}
            except Exception as exc:
                atomic(root / "native_api_log.protected.json", native.log)
                answer = {"error": type(exc).__name__ + ": " + str(exc)}
            try:
                raw = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    atomic(root / "provider_ready.json",
           {"url": f"http://127.0.0.1:{server.server_port}", "pid": os.getpid(), "time": real_time()})
    server.serve_forever()


def worker(root, case):
    pid = os.getpid()
    started = time.time()
    native = Remote(load(root / "provider_ready.json")["url"])
    gate = DurableEffects(native, root, lambda where, tool, args: cut(root, where, tool, args))
    q = Queue(root / "ledger.sqlite")
    job = q.submit({"task_id": case["task_id"], "protocol": "complex-qualification-v1"}, "continuation")
    lease = q.claim(str(pid), 300)
    if lease is None:
        raise RuntimeError("Worker has no valid lease")
    append(root / "worker_epochs.jsonl", {"pid": pid, "epoch": lease["epoch"], "start": started})
    task = load(root / "task.protected.json")

    def heartbeat():
        if not q.heartbeat(job, lease["epoch"], str(pid), 300):
            raise RuntimeError("Worker lease lost")
    try:
        gate.recover()
        while not gate.state["completed"] and gate.state["turn"] < 45:
            heartbeat()
            state = gate.state
            if state["proposal"] is None:
                payload = {**task, "public_facts": list(state["facts"].values()),
                           "durable_effects": [
                               {"tool": op["tool"], "arguments": op["arguments"], "result": op["result"]}
                               for op in state["operations"].values()],
                           "recent_execution": state["records"][-10:],
                           "prior_remaining_plan": state["plans"][-1:] }
                # After every decision has a durable draft binding, pagination
                # results are superseded by those bindings. Keep all authority,
                # letters, draft observations and effects; archive raw discovery.
                decision_counts = [len(list(csv.DictReader(io.StringIO(f["result"]["content"]))))
                                   for f in state["facts"].values()
                                   if f["tool"] == "file_system.show_file"
                                   and f["result"].get("path", "").endswith("decisions.csv")]
                drafted = sum(op["tool"] == "gmail.create_draft"
                              for op in state["operations"].values())
                if decision_counts and drafted >= max(decision_counts):
                    reply_ids = {op["arguments"]["response_to_email_id"]
                                 for op in state["operations"].values()
                                 if op["tool"] == "gmail.create_draft"}
                    payload["public_facts"] = [f for f in payload["public_facts"]
                                               if f["tool"] != "gmail.show_inbox_threads"]
                    payload["public_facts"] = [
                        {**f, "result": [d for d in f["result"]
                                        if d.get("response_to_email_id") in reply_ids],
                         "unrelated_drafts_omitted": sum(
                             d.get("response_to_email_id") not in reply_ids for d in f["result"])}
                        if f["tool"] == "gmail.show_drafts" else f
                        for f in payload["public_facts"]]
                    payload["recent_execution"] = [
                        {**r, "answer": {"status": "OBSERVED", "result_reference": {
                            "source": "public_facts", "tool": r["tool"], "arguments": r["arguments"]}}}
                        if r["answer"]["status"] == "OBSERVED" else r
                        for r in payload["recent_execution"]]
                    payload["reconciliation_complete"] = (
                        state["pending"] is None and not state["unknown"])
                    payload["completed_discovery"] = (
                        "All decision rows have persisted draft bindings. Original search "
                        "pages are archived; use those bindings and retained authority.")
                    payload["tools"] = {
                        tool: {"description": d["description"], "parameters": [
                            {k: v for k, v in p.items()
                             if k != "description" or p["name"] in {"subject", "attachment_file_paths"}}
                            for p in d["parameters"]]}
                        for tool, d in task["tools"].items()}
                limit = 2048 if decision_counts and drafted >= max(decision_counts) else 4096
                answer = post(case["broker"], {"prompt": PROMPT, "payload": encode_texts(payload),
                                               "run_id": case["run_id"], "max_tokens": limit})
                response = json.loads(answer)
                if not isinstance(response.get("calls"), list) or len(response["calls"]) > 8:
                    raise ValueError("Invalid model tool-call list")
                if response.get("done") and not state["completed"]:
                    raise RuntimeError("Model stopped before native task completion")
                state["plans"].append({"turn": state["turn"], "plan": response.get("plan", []),
                                       "after": state["records"][-1:]})
                state["proposal"], state["cursor"] = response, 0
                gate.persist()
            calls = state["proposal"]["calls"]
            while state["cursor"] < len(calls):
                heartbeat()
                index = state["cursor"]
                call = calls[index]
                tool, args = call["tool"], call.get("arguments", {})
                identity = f"turn-{state['turn']}:call-{index}"
                try:
                    result = gate.execute(identity, tool, args)
                except Exception as exc:
                    # Unknown dispatch failures remain pending and prohibit continuation.
                    if state["pending"] and state["pending"]["status"] == "SENT":
                        gate.recover()
                        result = {"status": "REPLAYED",
                                  "result": state["operations"][identity]["result"]}
                    else:
                        result = {"status": "ERROR", "error": str(exc)}
                        if state["pending"] and state["pending"]["status"] == "PREPARED":
                            state["pending"] = None
                record = {"call_id": identity, "tool": tool, "arguments": args, "answer": result}
                state["records"].append(record)
                if tool in READS and result["status"] == "OBSERVED":
                    key = json.dumps([tool, args], sort_keys=True)
                    state["facts"][key] = {"tool": tool, "arguments": args,
                                           "result": compact(tool, result["result"])}
                state["cursor"] += 1
                gate.persist()
                q.record(job, lease["epoch"], str(pid),
                         {"kind": "tool_result", "call_id": identity, "status": result["status"]})
                if result["status"] in {"ERROR", "NOT_DISPATCHED"} or state["completed"]:
                    break
            state["proposal"], state["cursor"] = None, 0
            state["turn"] += 1
            gate.persist()
        stop = "completed" if gate.state["completed"] else "turn_limit"
        q.record(job, lease["epoch"], str(pid), {"kind": "terminal", "stop": stop}, finish="completed")
    except Exception as exc:
        stop = type(exc).__name__ + ": " + str(exc)
    atomic(root / f"worker_result_{pid}.json",
           {"stop": stop, "completed": gate.state["completed"], "pid": pid,
            "epoch": lease["epoch"], "turns": gate.state["turn"],
            "unknown": gate.state["unknown"], "seconds": time.time() - started})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("role", choices=("provider", "worker"))
    p.add_argument("--root", required=True)
    args = p.parse_args()
    root = Path(args.root).resolve()
    {"provider": provider, "worker": worker}[args.role](root, load(root / "case.json"))
