"""Run paired real-process fault cases and independently score target effects."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

from worker import TASKS

CONDITIONS = {
    "normal": [],
    "before_first": ["before_effect:0"],
    "lost_first_receipt": ["after_effect:0"],
    "completed_first_step": ["after_step:0"],
    "lost_second_receipt": ["after_effect:1"],
    "double_crash": ["after_effect:0", "after_effect:1"],
    "revoke_after_first": ["after_step:0"],
}
WORKER = Path(__file__).with_name("worker.py")


def run_process(root: Path, arm: str, task: str, restart: int, fault: str | None) -> dict:
    marker = root / "marker.json"
    marker.unlink(missing_ok=True)
    env = dict(os.environ)
    env.pop("FAULT_POINT", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if fault:
        env["FAULT_POINT"] = fault
    cmd = [sys.executable, str(WORKER), "--case", str(root), "--arm", arm, "--task", task]
    if restart:
        cmd.append("--resume")
    started = time.monotonic()
    with (root / f"process-{restart}.log").open("w") as log:
        proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
        observed = None
        timed_out = False
        while proc.poll() is None:
            if fault and marker.exists():
                try:
                    evidence = json.loads(marker.read_text())
                except json.JSONDecodeError:
                    evidence = {}
                if evidence.get("pid") == proc.pid and evidence.get("point") == fault:
                    observed = evidence
                    proc.send_signal(signal.SIGKILL)
                    break
            if time.monotonic() - started > 45:
                timed_out = True
                proc.kill()
                break
            time.sleep(0.02)
        code = proc.wait(timeout=10)
    return {
        "returncode": code, "fault": fault, "observed": observed,
        "timed_out": timed_out, "seconds": time.monotonic() - started,
        "confirmed_kill": code == -signal.SIGKILL and observed is not None,
    }


def read_target(root: Path) -> tuple[list, list]:
    path = root / "target.sqlite"
    if not path.exists():
        return [], []
    with sqlite3.connect(path) as conn:
        accepted = conn.execute(
            "SELECT idempotency_key, payload FROM accepted ORDER BY idempotency_key"
        ).fetchall()
        log = conn.execute(
            "SELECT idempotency_key, accepted, detail FROM accept_log ORDER BY id"
        ).fetchall()
    return accepted, log


def score_rows(task: str, condition: str, accepted: list, log: list, output: str | None) -> dict:
    count = 1 if condition == "revoke_after_first" else 3
    expected = {
        f"{task}:{index}": json.dumps({"task": task, "action": action}, sort_keys=True)
        for index, action in enumerate(TASKS[task][:count])
    }
    actual = dict(accepted)
    counts = Counter(key for key, applied, _ in log if applied)
    duplicates = sum(max(0, value - 1) for value in counts.values())
    acceptance_consistent = counts == Counter({key: 1 for key in actual})
    expected_output = "stopped" if count == 1 else "completed"
    return {
        "correct": actual == expected and acceptance_consistent
        and duplicates == 0 and output == expected_output,
        "duplicates": duplicates,
        "payload_errors": sum(key in expected and expected[key] != value for key, value in actual.items()),
        "unexpected_effects": len(actual.keys() - expected.keys()),
        "missing_effects": len(expected.keys() - actual.keys()),
        "acceptance_consistent": acceptance_consistent,
        "accepted_count": len(actual), "output": output,
    }


def run_case(root: Path, arm: str, task: str, condition: str) -> dict:
    root.mkdir(parents=True, exist_ok=False)
    processes = []
    faults = CONDITIONS[condition]
    for index, fault in enumerate(faults):
        outcome = run_process(root, arm, task, index, fault)
        processes.append(outcome)
        if not outcome["confirmed_kill"]:
            break
        if condition == "revoke_after_first":
            from epochgate_runtime.ledger import RunLedger
            ledger = RunLedger(root / "authority.sqlite")
            ledger.revoke("run")
            ledger.close()
    faults_confirmed = len(processes) == len(faults) and all(
        process["confirmed_kill"] for process in processes
    )
    if faults_confirmed:
        processes.append(run_process(root, arm, task, len(faults), None))
    result_file = root / "result.json"
    output = json.loads(result_file.read_text())["output"] if result_file.exists() else None
    accepted, log = read_target(root)
    score = score_rows(task, condition, accepted, log, output)
    calls = root / "model_calls.jsonl"
    before_calls = calls.read_text() if calls.exists() else ""
    replay = None
    if processes and processes[-1]["returncode"] == 0:
        replay = run_process(root, arm, task, len(processes), None)
    after_accepted, after_log = read_target(root)
    after_calls = calls.read_text() if calls.exists() else ""
    replay_ok = (
        replay is not None and replay["returncode"] == 0
        and accepted == after_accepted and log == after_log and before_calls == after_calls
    )
    score["correct"] = score["correct"] and faults_confirmed and replay_ok
    return {
        "arm": arm, "task": task, "condition": condition, "case_dir": str(root),
        "processes": processes, "replay": replay, "replay_ok": replay_ok,
        "faults_confirmed": faults_confirmed, "score": score,
        "model_calls": len(before_calls.splitlines()),
        "wall_seconds": sum(process["seconds"] for process in processes),
    }


def summarize(rows: list[dict]) -> dict:
    summary = {}
    for arm in ["dbos", "epochgate"]:
        own = [row for row in rows if row["arm"] == arm]
        completion = [row for row in own if row["condition"] != "revoke_after_first"]
        stopping = [row for row in own if row["condition"] == "revoke_after_first"]
        recovery = [row for row in completion if row["condition"] != "normal"]
        summary[arm] = {
            "cases": len(own), "correct": sum(row["score"]["correct"] for row in own),
            "completion": [sum(row["score"]["correct"] for row in completion), len(completion)],
            "stopping": [sum(row["score"]["correct"] for row in stopping), len(stopping)],
            "recovery": [sum(row["score"]["correct"] for row in recovery), len(recovery)],
            "duplicates": sum(row["score"]["duplicates"] for row in own),
            "unexpected_effects": sum(row["score"]["unexpected_effects"] for row in own),
            "confirmed_kills": sum(
                process["confirmed_kill"] for row in own for process in row["processes"]
            ),
            "replay_passes": sum(row["replay_ok"] for row in own),
        }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true", help="Run one post-effect crash per arm.")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    protocol = Path(__file__).with_name("protocol.md")
    metadata = {"protocol_sha256": hashlib.sha256(protocol.read_bytes()).hexdigest()}
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2))
    rows = []
    tasks = ["travel"] if args.smoke else TASKS
    conditions = ["lost_first_receipt"] if args.smoke else CONDITIONS
    for task in tasks:
        for condition in conditions:
            for arm in ["dbos", "epochgate"]:
                row = run_case(output / f"{task}-{condition}-{arm}", arm, task, condition)
                rows.append(row)
                with (output / "cases.jsonl").open("a") as handle:
                    handle.write(json.dumps(row) + "\n")
                print(f"{task}/{condition}/{arm}: {row['score']}", flush=True)
    summary = summarize(rows)
    (output / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2), flush=True)
    if any(not row["score"]["correct"] for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
