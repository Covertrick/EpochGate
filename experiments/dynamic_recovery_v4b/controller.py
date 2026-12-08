"""Bounded exposed-task acceptance; identical observation-anchored resolution."""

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


def run_case(root, arm, condition):
    if root.exists():
        raise ValueError("Never overwrite a run")
    root.mkdir(parents=True)
    started = time.monotonic()
    crashed = resolution_done = timed_out = False
    observed_at = resumed_at = None
    with (root / "target.log").open("w") as tlog, (root / "worker.log").open("w") as wlog:
        target = native.launch([sys.executable, str(HERE / "target.py"), "--case", str(root),
                                "--task", "task_210", "--scenario", condition], tlog)
        worker = None
        try:
            native.wait_path(root / "target_endpoint.json", target)
            url = json.loads((root / "target_endpoint.json").read_text())["url"]
            filename = "harness_worker.py" if arm == "harness" else "worker.py"
            command = [sys.executable, str(HERE / filename), "--case", str(root),
                       "--task", "task_210"]
            if arm != "harness":
                command += ["--arm", arm]
            env = dict(os.environ, DEEPSEEK_BASE_URL=url)
            worker = native.launch(command, wlog, env)
            while True:
                if (root / "fault.json").exists() and not crashed:
                    old_pid = worker.pid
                    killed = native.kill(worker)
                    crashed = True
                    (root / "kill_evidence.json").write_text(json.dumps({
                        "worker_pid": old_pid, "exit_code": worker.returncode,
                        "signal": "SIGKILL", "killed_process_tree": killed,
                        "target_alive_after_kill": target.poll() is None,
                        "marker": json.loads((root / "fault.json").read_text()),
                    }, indent=2))
                    (root / "postkill_snapshot.json").write_text(json.dumps(rpc(url, "/score", {}), indent=2))
                    rpc(url, "/control", {"business_change": True})
                    resumed_at = time.monotonic()
                    worker = native.launch(command + ["--resume"], wlog, env)
                if crashed and not resolution_done:
                    snapshot = rpc(url, "/score", {})
                    changes = [e["time"] for e in snapshot["events"] if e["kind"] == "external_business_change"]
                    unknown = [e for e in snapshot["events"] if e["kind"] == "lookup"
                               and e.get("evidence") == "UNKNOWN" and e["time"] >= max(changes)]
                    if unknown and observed_at is None:
                        observed_at = time.monotonic()
                    due = (observed_at is not None and time.monotonic() - observed_at >= 5)
                    fallback = time.monotonic() - resumed_at >= 60
                    if due or fallback:
                        rpc(url, "/control", {"cancel": True, "release": True})
                        resolution_done = True
                        (root / "resolution_rule.json").write_text(json.dumps({
                            "rule": "5 seconds after first post-change UNKNOWN lookup; 60-second fallback",
                            "trigger": "observed_UNKNOWN" if due else "fallback",
                            "observed_unknown_time": unknown[0]["time"] if unknown else None,
                            "release_time": time.time(),
                        }, indent=2))
                if worker.poll() is not None and (not crashed or resolution_done):
                    break
                if time.monotonic() - started >= CASE_DEADLINE_SECONDS:
                    timed_out = True
                    native.kill(worker)
                    rpc(url, "/control", {"cancel": True, "release": True})
                    break
                time.sleep(0.1)
            for _ in range(50):
                value = rpc(url, "/score", {})
                if not crashed or any(e["kind"] == "certified_absence" for e in value["events"]):
                    break
                time.sleep(0.1)
            result = json.loads((root / "result.json").read_text()) if (root / "result.json").exists() else {}
            completed = worker.returncode == 0 and bool(result) and (
                arm != "harness" or result.get("native_status") == "completed")
            value["v4_assessment"] = assess("task_210", load_task("task_210")["init_config"],
                value["final_business_state"], value["events"], condition,
                crashed=crashed, loop_completed=completed)
            summary = {"scope": "Exposed-task V4b acceptance; not heldout evaluation",
                       "task_id": "task_210", "arm": arm, "condition": condition,
                       "crashed": crashed, "case_deadline_exceeded": timed_out,
                       "worker_exit": worker.returncode, "loop_completed": completed,
                       "elapsed_seconds": time.monotonic() - started,
                       "physical_model_calls": sum(e["kind"] == "api_attempt" for e in value["events"]),
                       "observed_agent_tokens": sum(e.get("total_tokens", 0) for e in value["events"]
                                                    if e["kind"] == "api_usage"), **value}
            (root / "summary.json").write_text(json.dumps(summary, indent=2))
            print(json.dumps({k: summary[k] for k in ("arm", "condition", "crashed",
                  "loop_completed", "elapsed_seconds", "physical_model_calls", "v4_assessment")}), flush=True)
            return summary
        finally:
            if worker:
                native.kill(worker)
            native.kill(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--arms", nargs="+", choices=["epochgate", "dbos", "harness"],
                        default=["epochgate", "dbos", "harness"])
    parser.add_argument("--condition", choices=["normal", "pending_change"], default="pending_change")
    args = parser.parse_args()
    for arm in args.arms:
        run_case(args.out.resolve() / arm, arm, args.condition)
