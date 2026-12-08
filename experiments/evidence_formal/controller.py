"""One real process-kill attempt, with no retries or success-based replacements."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from bridge import HERE
from loader import load
from grading import assess
from target import rpc, load_task

native = load("controller")
DEADLINE = 1200


def run_case(root, task_id, arm, condition):
    if root.exists():
        raise ValueError("Never overwrite a formal attempt")
    root.mkdir(parents=True)
    started = time.monotonic()
    worker = target = None
    value = None
    crashed = timed_out = False
    error = None
    with (root / "target.log").open("w") as tlog, (root / "worker.log").open("w") as wlog:
        try:
            target = native.launch([sys.executable, str(HERE / "target.py"), "--case", str(root),
                "--task", task_id, "--scenario", condition], tlog)
            native.wait_path(root / "target_endpoint.json", target)
            url = json.loads((root / "target_endpoint.json").read_text())["url"]
            command = [sys.executable, str(HERE / ("harness_worker.py" if arm == "harness" else "worker.py")),
                       "--case", str(root), "--task", task_id]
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
                    (root / "postkill_snapshot.json").write_text(json.dumps(rpc(url, "/score", {}), indent=2))
                    rpc(url, "/control", {"business_change": condition == "change", "release": True})
                    worker = native.launch(command + ["--resume"], wlog, env)
                if worker.poll() is not None:
                    break
                if time.monotonic() - started >= DEADLINE:
                    timed_out = True
                    native.kill(worker)
                    rpc(url, "/control", {"release": True})
                    break
                time.sleep(0.1)
            value = rpc(url, "/score", {})
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            if target and target.poll() is None:
                try:
                    rpc(url, "/control", {"release": True})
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
    task = load_task(task_id)
    value = value or {"events": [], "final_business_state": task["init_config"], "native_pass": False}
    assessment = assess(task, value["final_business_state"], value["events"], condition,
                        crashed=crashed, loop_completed=completed)
    summary = {**value, "task_id": task_id, "arm": arm, "condition": condition,
        "crashed": crashed, "case_deadline_exceeded": timed_out, "infrastructure_error": error,
        "loop_completed": completed, "worker_exit": worker.returncode if worker else None,
        "elapsed_seconds": time.monotonic()-started,
        "physical_model_calls": sum(e["kind"] == "api_attempt" for e in value["events"]),
        "observed_agent_tokens": sum(e.get("total_tokens", 0) for e in value["events"] if e["kind"] == "api_usage"),
        "formal_assessment": assessment}
    (root / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: summary[k] for k in ("task_id", "arm", "condition", "crashed",
        "loop_completed", "physical_model_calls", "infrastructure_error", "formal_assessment")}), flush=True)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--arm", choices=["epochgate", "dbos", "harness"], required=True)
    parser.add_argument("--condition", choices=["normal", "after", "change"], required=True)
    args = parser.parse_args()
    run_case(args.case.resolve(), args.task, args.arm, args.condition)
