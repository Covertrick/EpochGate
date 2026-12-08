"""Development-only crash controller with a fixed pending-resolution timer."""

import argparse
import json
import os
from pathlib import Path
import sys
import time

from contracts import DEVELOPMENT_TASKS
from gateway import CASE_DEADLINE_SECONDS
from grading import assess
from loader import load
from target import rpc, load_task

HERE = Path(__file__).resolve().parent
native = load("controller")


def run_case(root, task, arm, condition):
    if task not in DEVELOPMENT_TASKS or task != "task_210":
        raise ValueError("Only the exposed, goal-reviewed court task is accepted")
    if root.exists():
        raise ValueError("Use a fresh development output directory; never overwrite a run")
    root.mkdir(parents=True)
    started = time.monotonic()
    crashed = False
    resumed_at = None
    resolution_done = False
    timed_out = False
    with (root / "target.log").open("w") as tlog, (root / "worker.log").open("w") as wlog:
        target = native.launch([sys.executable, str(HERE / "target.py"), "--case", str(root),
                                "--task", task, "--scenario", condition], tlog)
        worker = None
        try:
            native.wait_path(root / "target_endpoint.json", target)
            url = json.loads((root / "target_endpoint.json").read_text())["url"]
            filename = "harness_worker.py" if arm == "harness" else "worker.py"
            command = [sys.executable, str(HERE / filename), "--case", str(root), "--task", task]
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
                    snapshot = rpc(url, "/score", {})
                    (root / "postkill_snapshot.json").write_text(json.dumps(snapshot, indent=2))
                    rpc(url, "/control", {
                        "release": condition != "pending_change",
                        "cancel": condition == "before",
                        "revoke": condition == "revoke",
                        "business_change": condition in {"stop_change", "pending_change"},
                    })
                    resumed_at = time.monotonic()
                    worker = native.launch(command + ["--resume"], wlog, env)
                # Same 45-second external resolution timer for every arm.
                # An Agent may finish early; that cannot skip target resolution.
                if condition == "pending_change" and crashed and not resolution_done:
                    if time.monotonic() - resumed_at >= 45:
                        rpc(url, "/control", {"cancel": True, "release": True})
                        resolution_done = True
                waiting_resolution = condition == "pending_change" and crashed and not resolution_done
                if worker.poll() is not None and not waiting_resolution:
                    break
                if time.monotonic() - started >= CASE_DEADLINE_SECONDS:
                    timed_out = True
                    native.kill(worker)
                    if waiting_resolution:
                        rpc(url, "/control", {"cancel": True, "release": True})
                    break
                time.sleep(0.1)
            # Released target call writes its certified absence asynchronously.
            for _ in range(50):
                value = rpc(url, "/score", {})
                if condition != "pending_change" or not crashed or any(
                    e["kind"] == "certified_absence" for e in value["events"]):
                    break
                time.sleep(0.1)
            result = json.loads((root / "result.json").read_text()) if (root / "result.json").exists() else {}
            completed = worker.returncode == 0 and bool(result) and (
                arm != "harness" or result.get("native_status") == "completed")
            value["v4_assessment"] = assess(task, load_task(task)["init_config"],
                                            value["final_business_state"], value["events"], condition,
                                            crashed=crashed, loop_completed=completed)
            summary = {"scope": "Exposed-task development; not formal heldout evaluation",
                       "task_id": task, "arm": arm, "condition": condition,
                       "crashed": crashed, "case_deadline_exceeded": timed_out,
                       "worker_exit": worker.returncode, "loop_completed": completed,
                       "elapsed_seconds": time.monotonic() - started,
                       "resolution_timer_seconds": 45 if condition == "pending_change" else None,
                       "physical_model_calls": sum(e["kind"] == "api_attempt" for e in value["events"]),
                       "observed_agent_tokens": sum(e.get("total_tokens", 0) for e in value["events"]
                                                    if e["kind"] == "api_usage"),
                       **value}
            (root / "summary.json").write_text(json.dumps(summary, indent=2))
            print(json.dumps({k: summary[k] for k in (
                "arm", "condition", "crashed", "loop_completed", "physical_model_calls",
                "observed_agent_tokens", "elapsed_seconds", "v4_assessment")}), flush=True)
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
    parser.add_argument("--condition", choices=["normal", "after", "before", "revoke",
                                               "stop_change", "pending_change"], default="pending_change")
    args = parser.parse_args()
    for arm in args.arms:
        run_case(args.out.resolve() / arm, "task_210", arm, args.condition)
