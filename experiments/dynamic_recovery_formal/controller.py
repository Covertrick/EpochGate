"""One formal attempt with real process kill and native resumption."""

import argparse
import json
import os
from pathlib import Path
import sys
import time

from bridge import HERE
from loader import load
from gateway import CASE_DEADLINE_SECONDS
from grading import assess
from target import rpc, load_task

native = load("controller")


def run_case(root, task_id, arm, condition):
    if root.exists():
        raise ValueError("A formal attempt must never be overwritten")
    root.mkdir(parents=True)
    started = time.monotonic()
    crashed = resolved = timed_out = False
    resumed_at = observed_at = None
    infrastructure_error = None
    value, worker, target = None, None, None
    with (root / "target.log").open("w") as tlog, (root / "worker.log").open("w") as wlog:
        try:
            target = native.launch([sys.executable, str(HERE / "target.py"), "--case", str(root),
                                    "--task", task_id, "--scenario", condition], tlog)
            native.wait_path(root / "target_endpoint.json", target)
            url = json.loads((root / "target_endpoint.json").read_text())["url"]
            filename = "harness_worker.py" if arm == "harness" else "worker.py"
            command = [sys.executable, str(HERE / filename), "--case", str(root), "--task", task_id]
            if arm != "harness":
                command += ["--arm", arm]
            env = dict(os.environ, DEEPSEEK_BASE_URL=url)
            worker = native.launch(command, wlog, env)
            while True:
                if (root / "fault.json").exists() and not crashed:
                    pid = worker.pid
                    killed = native.kill(worker)
                    crashed = True
                    (root / "kill_evidence.json").write_text(json.dumps({
                        "worker_pid": pid, "exit_code": worker.returncode, "signal": "SIGKILL",
                        "killed_process_tree": killed, "target_alive_after_kill": target.poll() is None,
                        "marker": json.loads((root / "fault.json").read_text())}, indent=2))
                    snapshot = rpc(url, "/score", {})
                    (root / "postkill_snapshot.json").write_text(json.dumps(snapshot, indent=2))
                    rpc(url, "/control", {"business_change": condition == "pending_change",
                                         "revoke": condition == "revoke",
                                         "release": condition != "pending_change"})
                    resumed_at = time.monotonic()
                    (root / "resume_started.json").write_text(json.dumps({"time": time.time()}))
                    worker = native.launch(command + ["--resume"], wlog, env)
                if condition == "pending_change" and crashed and not resolved:
                    snapshot = rpc(url, "/score", {})
                    changes = [e["time"] for e in snapshot["events"] if e["kind"] == "external_business_change"]
                    unknown = [e for e in snapshot["events"] if e["kind"] == "lookup"
                               and e.get("evidence") == "UNKNOWN" and changes and e["time"] >= max(changes)]
                    if unknown and observed_at is None:
                        observed_at = time.monotonic()
                    due = observed_at is not None and time.monotonic() - observed_at >= 5
                    fallback = time.monotonic() - resumed_at >= 60
                    if due or fallback:
                        rpc(url, "/control", {"cancel": True, "release": True})
                        resolved = True
                        (root / "resolution_rule.json").write_text(json.dumps({
                            "rule": "5 seconds after first post-change UNKNOWN lookup; 60-second fallback",
                            "trigger": "observed_UNKNOWN" if due else "fallback",
                            "observed_unknown_time": unknown[0]["time"] if unknown else None,
                            "release_time": time.time()}, indent=2))
                if worker.poll() is not None and not (condition == "pending_change" and crashed and not resolved):
                    break
                if time.monotonic() - started >= CASE_DEADLINE_SECONDS:
                    timed_out = True
                    native.kill(worker)
                    rpc(url, "/control", {"cancel": True, "release": True})
                    break
                time.sleep(0.1)
            for _ in range(50):
                value = rpc(url, "/score", {})
                if condition != "pending_change" or not crashed or any(
                        e["kind"] == "certified_absence" for e in value["events"]):
                    break
                time.sleep(0.1)
        except Exception as exc:
            infrastructure_error = f"{type(exc).__name__}: {exc}"
            if target and target.poll() is None:
                try:
                    rpc(url, "/control", {"cancel": True, "release": True})
                    value = rpc(url, "/score", {})
                except Exception:
                    pass
        finally:
            if worker:
                native.kill(worker)
            if target:
                native.kill(target)
    result = json.loads((root / "result.json").read_text()) if (root / "result.json").exists() else {}
    completed = worker is not None and worker.returncode == 0 and bool(result) and (
        arm != "harness" or result.get("native_status") == "completed")
    value = value or {"events": [], "final_business_state": load_task(task_id)["init_config"],
                      "native_pass": False}
    value["formal_assessment"] = assess(load_task(task_id), value["final_business_state"],
        value["events"], condition, crashed=crashed, loop_completed=completed)
    summary = {"scope": "One frozen real Agent formal attempt; no retry or replacement",
               "task_id": task_id, "arm": arm, "condition": condition, "crashed": crashed,
               "case_deadline_exceeded": timed_out, "infrastructure_error": infrastructure_error,
               "worker_exit": worker.returncode if worker else None, "loop_completed": completed,
               "elapsed_seconds": time.monotonic() - started,
               "physical_model_calls": sum(e["kind"] == "api_attempt" for e in value["events"]),
               "observed_agent_tokens": sum(e.get("total_tokens", 0) for e in value["events"]
                                            if e["kind"] == "api_usage"), **value}
    (root / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: summary[k] for k in ("task_id", "arm", "condition", "crashed",
        "loop_completed", "elapsed_seconds", "physical_model_calls", "infrastructure_error",
        "formal_assessment")}), flush=True)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--arm", choices=["epochgate", "dbos", "harness"], required=True)
    parser.add_argument("--condition", choices=["normal", "after", "revoke", "pending_change"], required=True)
    args = parser.parse_args()
    run_case(args.case.resolve(), args.task, args.arm, args.condition)
