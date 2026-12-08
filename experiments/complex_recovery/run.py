"""Run bounded real-Agent qualifications; retain failures and exposure shortfalls."""
import argparse
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import signal
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from common import HERE, Queue, atomic, append, post, fingerprint
from budget import BudgetClient

CASES = [
    {"task_id": "a97e35d_2", "slot": 2},
    {"task_id": "a97e35d_3", "slot": 3},
]
CUTS = [
    {"id": 0, "where": "before_dispatch", "tool": "gmail.upload_attachments_to_draft",
     "change": "move_attachment"},
    {"id": 1, "where": "after_commit", "tool": "gmail.send_email_from_draft", "change": None},
    {"id": 2, "where": "before_dispatch", "tool": "gmail.send_email_from_draft",
     "change": "delete_unsent_draft"},
]


def broker(client):
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                with lock:
                    spent = sum(e["usage"]["prompt_tokens"] + e["usage"]["completion_tokens"]
                                for e in client.events if e["kind"] == "response"
                                and e["run_id"] == body["run_id"])
                    count = sum(e["kind"] == "reserve" and e["run_id"] == body["run_id"]
                                for e in client.events)
                    if spent >= 250000 or count >= 35:
                        raise RuntimeError("Persistent per-run budget reached")
                    answer = {"result": client.complete(body["prompt"], body["payload"],
                                                        run_id=body["run_id"],
                                                        max_tokens=body["max_tokens"])}
            except Exception as exc:
                answer = {"error": type(exc).__name__ + ": " + str(exc)}
            raw = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def load(path):
    return json.loads(Path(path).read_text())


def run_one(session, case, condition, broker_url, resume=None):
    run_id = f"task{case['slot']}_{condition}"
    root = session / run_id
    root.mkdir()
    case = {**copy.deepcopy(case), "run_id": run_id, "condition": condition,
            "experiment": session.name + "_" + run_id, "broker": broker_url,
            "native_root": "/tmp/epochgate-appworld-pilot-20261204"}
    atomic(root / "case.json", case)
    planned = [] if condition == "normal" else copy.deepcopy(CUTS)
    cursor = 0

    def arm():
        atomic(root / "cut_setting.json", {"cuts": planned[cursor:cursor+1]})
    arm()
    children, logs, starts, kills, changes = [], [], [], [], []
    if resume:
        prior = load(resume / "result.json")
        if prior["task_id"] != case["task_id"] or prior["condition"] != condition:
            raise ValueError("Continuation does not match the retained native task/condition")
        if not (resume / f"worker_result_{prior['pid']}.json").exists():
            raise ValueError("Prior owner has no durable terminal result")
        case.update(resume_checkpoint=str(resume / "final_checkpoint"),
                    resume_api_log=str(resume / "native_api_log.protected.json"),
                    resume_from=str(resume), continued_after_budget_stop=True)
        atomic(root / "case.json", case)
        shutil.copy2(resume / "worker_state.protected.json", root / "worker_state.protected.json")
        shutil.copy2(resume / "ledger.sqlite", root / "ledger.sqlite")
        queue = Queue(root / "ledger.sqlite")
        with queue.transaction() as db:
            db.execute("UPDATE jobs SET deadline=0 WHERE status='running'")
        atomic(root / "continuation_provenance.json",
               {"prior_run_completed_controller_cleanup": str(resume / "result.json"),
                "prior_terminal_worker": prior["pid"], "provider_restarted_from_native_checkpoint": True,
                "copied_durable_queue_preserves_epochs": True})
        cursor = prior["cutpoints_reached"]
        starts = prior["worker_pids"]
        for name, target in (("kill_evidence.jsonl", kills), ("changes.protected.jsonl", changes)):
            source = resume / name
            if source.exists():
                target.extend(json.loads(line) for line in source.read_text().splitlines())
                shutil.copy2(source, root / name)
        arm()

    def launch(role):
        log = (root / f"{role}_{len(children)}.log").open("w")
        logs.append(log)
        proc = subprocess.Popen([sys.executable, str(HERE / "process.py"), role,
                                 "--root", str(root)], stdout=log, stderr=subprocess.STDOUT)
        children.append(proc)
        return proc

    started = time.time()
    provider = launch("provider")
    try:
        deadline = time.monotonic() + 90
        while not (root / "provider_ready.json").exists():
            if provider.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("Native provider startup failed")
            time.sleep(0.1)
        url = load(root / "provider_ready.json")["url"]
        worker = launch("worker")
        starts.append(worker.pid)
        deadline = time.monotonic() + 1500
        while worker.poll() is None:
            if provider.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("Provider or elapsed-time failure")
            if cursor < len(planned):
                item = planned[cursor]
                marker = root / f"cut_{item['id']}.protected.json"
                if marker.exists():
                    proof = load(marker)
                    if condition == "recovery":
                        old_pid = worker.pid
                        worker.send_signal(signal.SIGKILL)
                        code = worker.wait(timeout=10)
                        if code != -signal.SIGKILL or provider.poll() is not None:
                            raise RuntimeError("Kill exposure was not proven")
                        q = Queue(root / "ledger.sqlite")
                        with q.transaction() as db:
                            db.execute("UPDATE jobs SET deadline=0 WHERE status='running'")
                        kills.append({"index": cursor, "pid": old_pid, "exit_code": code,
                                      "provider_pid": provider.pid, "provider_alive": True,
                                      "where": item["where"], "time": time.time()})
                        append(root / "kill_evidence.jsonl", kills[-1])
                    args = proof["arguments"]
                    if item["change"] == "move_attachment":
                        source = args["attachment_file_paths"][0]
                        destination = source.rsplit("/", 1)[0] + "/relocated__" + source.rsplit("/", 1)[1]
                        result = post(url, {"tool": "file_system.move_file",
                                            "arguments": {"source_file_path": source,
                                                          "destination_file_path": destination},
                                            "kind": "external_change"})
                        changes.append({"index": cursor, "kind": item["change"],
                                        "arguments": {"source": source, "destination": destination},
                                        "result": result})
                    elif item["change"] == "delete_unsent_draft":
                        result = post(url, {"tool": "gmail.delete_draft",
                                            "arguments": {"draft_id": args["draft_id"]},
                                            "kind": "external_change"})
                        changes.append({"index": cursor, "kind": item["change"],
                                        "arguments": {"draft_id": args["draft_id"]}, "result": result})
                    if item["change"]:
                        append(root / "changes.protected.jsonl", changes[-1])
                    cursor += 1
                    arm()
                    atomic(root / f"release_{item['id']}.json", {"released": True})
                    if condition == "recovery":
                        worker = launch("worker")
                        starts.append(worker.pid)
            time.sleep(0.1)
        result = load(root / f"worker_result_{worker.pid}.json")
        score = post(url, {"action": "score"})
        result.update(native_success=score["success"], passed_tests=len(score["passes"]),
                      num_tests=score["num_tests"])
    except Exception as exc:
        result = {"stop": type(exc).__name__ + ": " + str(exc),
                  "completed": False, "native_success": False}
    finally:
        for proc in children:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
        for log in logs:
            log.close()
    result.update(run_id=run_id, task_id=case["task_id"], condition=condition,
                  actual_kills=len(kills), planned_kills=3 if condition == "recovery" else 0,
                  actual_changes=len(changes), planned_changes=0 if condition == "normal" else 2,
                  cutpoints_reached=cursor, worker_pids=starts, provider_pid=provider.pid,
                  seconds=time.time() - started, experiment=case["experiment"])
    if resume:
        result.update(continued_after_budget_stop=True, prefix_run=str(resume),
                      prefix_actual_kills=prior["actual_kills"],
                      prefix_seconds=prior["seconds"])
    atomic(root / "result.json", result)
    print(json.dumps(result), flush=True)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True)
    p.add_argument("--cap", type=float, default=3.0)
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--task", choices=("2", "3"))
    p.add_argument("--conditions", nargs="+", choices=("normal", "changes", "recovery"))
    p.add_argument("--resume")
    args = p.parse_args()
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=False)
    atomic(root / "frozen_source_sha256.json", {
        **{str(p): v for p, v in fingerprint(HERE).items() if "__pycache__" not in p},
        "shared_source": fingerprint(HERE.parent / "obligation_pilot")})
    atomic(root / "protocol.json", {"mode": "pilot" if args.pilot else "qualification",
                                    "cases": CASES, "conditions": ["normal", "changes", "recovery"],
                                    "cuts": CUTS, "cap_cny": args.cap, "task_filter": args.task,
                                    "condition_filter": args.conditions,
                                    "resume_from": args.resume,
                                    "minimum_agent_calls": 30, "minimum_tool_types": 6,
                                    "minimum_dependency_depth": 5,
                                    "minimum_observed_plan_adjustments": 2})
    client = BudgetClient(root / "model", cap=args.cap)
    server, url = broker(client)
    results = []
    try:
        cases = CASES[:1] if args.pilot else CASES
        conditions = ["normal"] if args.pilot else ["normal", "changes", "recovery"]
        if args.task:
            cases = [c for c in cases if str(c["slot"]) == args.task]
        if args.conditions:
            conditions = args.conditions
        for case in cases:
            for condition in conditions:
                results.append(run_one(root, case, condition, url,
                                       Path(args.resume).resolve() if args.resume else None))
                atomic(root / "results.json", results)
    finally:
        server.shutdown()
    cost = sum(e["cost_bound_cny"] for e in client.events if e["kind"] == "response")
    atomic(root / "accounting.json", {"requests": sum(e["kind"] == "reserve" for e in client.events),
                                     "cost_bound_cny": cost, "pending_bound_cny": client.pending,
                                     "cap_cny": args.cap})


if __name__ == "__main__":
    main()
