"""Process-isolated crash controller, deterministic split and trace collection."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from target import DATA, rpc

HERE = Path(__file__).resolve().parent


def wait_path(path, process, deadline=30):
    end = time.monotonic() + deadline
    while not path.exists():
        if process.poll() is not None:
            raise RuntimeError(f"Process exited {process.returncode} before {path.name}")
        if time.monotonic() > end:
            raise TimeoutError(str(path))
        time.sleep(0.05)


def launch(command, log, env=None):
    return subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                            env=env, start_new_session=True)


def kill(process, sig=signal.SIGKILL):
    descendants = []
    if process.poll() is None:
        # SDK runtimes may create their own process group. Stop the whole Agent
        # process tree while leaving the separately launched target untouched.
        rows = subprocess.check_output(["ps", "-axo", "pid=,ppid="], text=True)
        relations = [tuple(map(int, row.split())) for row in rows.splitlines() if row.strip()]
        descendants = [process.pid]
        for parent in descendants:
            descendants.extend(pid for pid, ppid in relations if ppid == parent and pid not in descendants)
        for pid in reversed(descendants):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        process.wait(timeout=10)
    return descendants


def run_case(root, task, arm, scenario, initialize_only=False):
    root.mkdir(parents=True, exist_ok=True)
    summary_path = root / "summary.json"
    if summary_path.exists():
        return json.loads(summary_path.read_text())
    start = time.time()
    with (root / "target.log").open("w") as target_log, (root / "worker.log").open("w") as log:
        target = launch([sys.executable, str(HERE / "target.py"), "--case", str(root),
                         "--task", task, "--scenario", scenario], target_log)
        worker = None
        try:
            wait_path(root / "target_endpoint.json", target)
            url = json.loads((root / "target_endpoint.json").read_text())["url"]
            env = dict(os.environ, DEEPSEEK_BASE_URL=url)
            worker_file = ("harness_worker.py" if arm == "harness" else "action_worker.py"
                           if arm in {"call4agents", "epochgate_action"} else "worker.py")
            command = [sys.executable, str(HERE / worker_file),
                       "--case", str(root), "--task", task]
            if arm != "harness":
                command += ["--arm", arm]
            if initialize_only:
                command += ["--initialize-only"]
            worker = launch(command, log, env)
            crashed, crash_time, resumed_time = False, None, None
            while worker.poll() is None:
                marker = root / "fault.json"
                if marker.exists() and not crashed:
                    crash_time = time.time()
                    old_pid = worker.pid
                    killed_pids = kill(worker)
                    crashed = True
                    (root / "kill_evidence.json").write_text(json.dumps({
                        "worker_pid": old_pid, "exit_code": worker.returncode,
                        "signal": "SIGKILL", "target_pid": target.pid,
                        "killed_process_tree": killed_pids,
                        "target_alive_after_kill": target.poll() is None,
                        "marker": json.loads(marker.read_text()), "time": crash_time}))
                    snapshot = rpc(url, "/score", {})
                    (root / "postkill_target_snapshot.json").write_text(json.dumps(snapshot, indent=2))
                    rpc(url, "/control", {"release": scenario != "pending", "revoke": scenario == "revoke",
                                          "cancel": scenario == "before",
                                          "business_change": scenario == "change"})
                    resumed_time = time.time()
                    extra = ["--denied"] if arm == "call4agents" and scenario == "revoke" else []
                    worker = launch(command + ["--resume"] + extra, log, env)
                if time.time() - start > 900:
                    kill(worker)
                    break
                time.sleep(0.1)
            score = rpc(url, "/score", {})
            summary = {"task_id": task, "arm": arm, "scenario": scenario,
                       "crashed": crashed, "worker_exit": worker.returncode,
                       "elapsed_seconds": time.time() - start,
                       "recovery_seconds": time.time() - resumed_time if resumed_time else None,
                       "result_saved": (root / "result.json").exists(), **score}
            summary_path.write_text(json.dumps(summary, indent=2, default=str))
            print(json.dumps({k: summary[k] for k in (
                "task_id", "arm", "scenario", "crashed", "worker_exit", "native_score",
                "elapsed_seconds")}), flush=True)
            return summary
        finally:
            if worker:
                kill(worker)
            kill(target)


def split():
    rows = [json.loads(line) for line in DATA.read_text().splitlines()]
    selected = []
    for difficulty in ("easy", "medium", "hard"):
        eligible = [r for r in rows if r["difficulty"] == difficulty
                    and r["task_solvable"] and r["task_id"] not in
                    {"task_001", "task_075", "task_222", "task_185"}]
        selected.append(min(eligible, key=lambda r: hashlib.sha256(r["task_id"].encode()).hexdigest()))
    return selected


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--phase", choices=["dev", "formal", "initialize"], required=True)
    parser.add_argument("--arms", nargs="+", default=["epochgate", "dbos", "harness"])
    parser.add_argument("--scenarios", nargs="+", default=["normal", "after", "revoke"])
    parser.add_argument("--tasks", nargs="+", default=["task_001"])
    args = parser.parse_args()
    args.out = args.out.resolve()
    if args.phase == "formal" and not (args.out.parent / "freeze.json").exists():
        raise RuntimeError("Formal evaluation requires a freeze manifest")
    if args.phase == "formal":
        from freeze import verify
        manifest = json.loads((args.out.parent / "freeze.json").read_text())
        verify(manifest)
        if not set(args.arms) <= set(manifest["arms"]) or not set(args.scenarios) <= set(manifest["scenarios"]):
            raise RuntimeError("Unfrozen arm or scenario")
    tasks = [t["task_id"] for t in manifest["held_out_tasks"]] if args.phase == "formal" else args.tasks
    for task in tasks:
        for scenario in args.scenarios:
            for arm in args.arms:
                run_case(args.out / f"{task}_{scenario}_{arm}", task, arm, scenario,
                         args.phase == "initialize")
