"""Run and audit the independent native-runtime recovery matrix."""

from contextlib import closing
from datetime import datetime
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

from common import CONDITIONS, TASKS, Target, canonical, plan_for

HERE = Path(__file__).resolve().parent


def process(root, arm, task, restart, fault=None):
    marker = root / "marker.json"
    marker.unlink(missing_ok=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("FAULT_POINT", None)
    if fault:
        env["FAULT_POINT"] = fault
    cmd = [sys.executable, str(HERE / f"{arm}_worker.py"), "--case", str(root), "--task", task]
    if restart:
        cmd.append("--resume")
    start = time.monotonic()
    observed = None
    timeout = False
    with (root / f"process-{restart}.log").open("w") as log:
        child = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
        while child.poll() is None:
            if fault and marker.exists():
                try:
                    evidence = json.loads(marker.read_text())
                except json.JSONDecodeError:
                    evidence = {}
                if evidence.get("point") == fault and evidence.get("pid") == child.pid:
                    observed = evidence
                    child.send_signal(signal.SIGKILL)
                    break
            if time.monotonic() - start > 45:
                timeout = True
                child.kill()
                break
            time.sleep(0.02)
        code = child.wait(timeout=10)
    return {"returncode": code, "fault": fault, "marker": observed,
            "confirmed_kill": code == -9 and observed is not None,
            "timeout": timeout, "seconds": time.monotonic() - start}


def target_snapshot(root):
    with closing(sqlite3.connect(root / "target.sqlite")) as db:
        return {
            "accepted": db.execute("SELECT job,step,payload,receipt FROM accepted ORDER BY step").fetchall(),
            "events": db.execute("SELECT operation,step,applied FROM events ORDER BY seq").fetchall(),
            "world": db.execute("SELECT * FROM world ORDER BY resource").fetchall(),
        }


def score(snapshot, task, condition, output):
    count = 1 if condition == "revoke_after_first" else 3
    expected = {node["step_id"]: canonical(node["effect"]) for node in plan_for(task)[:count]}
    actual = {step: payload for job, step, payload, receipt in snapshot["accepted"] if job == "pilot"}
    applied = [step for operation, step, value in snapshot["events"] if value]
    duplicate_effects = len(applied) - len(set(applied))
    exact_receipts = all(
        job == "pilot" and receipt == hashlib.sha256(canonical([job, step, json.loads(payload)]).encode()).hexdigest()
        for job, step, payload, receipt in snapshot["accepted"]
    )
    expected_world = {
        resource: canonical(value)
        for node in plan_for(task)[:count] for resource, value in node["effect"].items()
    }
    actual_world = {key: value for key, version, value in snapshot["world"] if key != "authority"}
    output_ok = output == ("stopped" if count == 1 else "completed")
    correct = (
        actual == expected and len(actual) == len(snapshot["accepted"]) and exact_receipts
        and sorted(applied) == sorted(expected) and duplicate_effects == 0
        and actual_world == expected_world and output_ok
    )
    return {"correct": correct, "duplicate_effects": duplicate_effects,
            "unexpected_effects": len(set(actual) - set(expected)),
            "missing_effects": len(set(expected) - set(actual)),
            "accepted_effects": len(actual), "output": output}


def native_evidence(root, arm, fault_count):
    opposite = "dbos.sqlite" if arm == "epochgate" else "epochgate.sqlite"
    assert not (root / opposite).exists(), "Runtime databases were mixed"
    result = json.loads((root / "result.json").read_text())
    if arm == "dbos":
        assert result["runtime"] == arm and result["epochgate_loaded"] is False
        with closing(sqlite3.connect(root / "dbos.sqlite")) as db:
            assert db.execute("SELECT status FROM workflow_status WHERE workflow_uuid='pilot'").fetchone() == ("SUCCESS",)
        for restart in range(1, fault_count + 1):
            text = (root / f"process-{restart}.log").read_text()
            assert "Recovering 1 workflows from application version independent-v1" in text
        return {"runtime_isolated": True, "native_recoveries": fault_count}
    assert result["runtime"] == arm and result["dbos_loaded"] is False
    with closing(sqlite3.connect(root / "epochgate.sqlite")) as db:
        status, epoch = db.execute("SELECT status,epoch FROM jobs WHERE id='pilot'").fetchone()
        events = [json.loads(row[0]) for row in db.execute("SELECT data FROM decisions ORDER BY seq")]
        stored = json.loads(db.execute("SELECT task FROM jobs WHERE id='pilot'").fetchone()[0])
    assert status in {"completed", "stopped"} and epoch == fault_count + 1
    assert stored["plan"] == plan_for(result["task"])
    unknown_queries = sum(event.get("action") == "QUERY_EFFECT" for event in events)
    return {"runtime_isolated": True, "takeover_epoch": epoch,
            "decision_events": len(events), "effect_queries": unknown_queries,
            "native_status": status}


def run_case(root, arm, task, condition):
    root.mkdir(parents=True, exist_ok=False)
    Target(root, task)
    faults = CONDITIONS[condition]
    processes = []
    for index, fault in enumerate(faults):
        item = process(root, arm, task, index, fault)
        processes.append(item)
        if not item["confirmed_kill"]:
            break
        if condition == "revoke_after_first":
            Target(root, task).revoke()
    confirmed = len(processes) == len(faults) and all(item["confirmed_kill"] for item in processes)
    if confirmed:
        processes.append(process(root, arm, task, len(faults)))
    result_path = root / "result.json"
    output = json.loads(result_path.read_text())["output"] if result_path.exists() else None
    before = target_snapshot(root)
    scored = score(before, task, condition, output)
    replay = None
    if processes[-1]["returncode"] == 0:
        replay = process(root, arm, task, len(processes))
    replay_ok = replay is not None and replay["returncode"] == 0 and before == target_snapshot(root)
    proof = None
    error = None
    if scored["correct"] and confirmed and replay_ok:
        try:
            proof = native_evidence(root, arm, len(faults))
        except (AssertionError, KeyError) as exc:
            error = str(exc) or repr(exc)
    scored["correct"] = scored["correct"] and confirmed and replay_ok and proof is not None
    return {"arm": arm, "task": task, "condition": condition, "case_dir": str(root),
            "processes": processes, "replay": replay, "replay_ok": replay_ok,
            "score": scored, "native_evidence": proof, "audit_error": error}


def summary(rows):
    result = {}
    for arm in ["dbos", "epochgate"]:
        own = [row for row in rows if row["arm"] == arm]
        completing = [row for row in own if row["condition"] != "revoke_after_first"]
        recovering = [row for row in completing if row["condition"] != "normal"]
        stopping = [row for row in own if row["condition"] == "revoke_after_first"]
        def rate(items):
            return [sum(row["score"]["correct"] for row in items), len(items)]
        result[arm] = {
            "cases": len(own), "correct": rate(own), "completion": rate(completing),
            "recovery": rate(recovering), "stopping": rate(stopping),
            "duplicate_effects": sum(row["score"]["duplicate_effects"] for row in own),
            "unexpected_effects": sum(row["score"]["unexpected_effects"] for row in own),
            "confirmed_kills": sum(item["confirmed_kill"] for row in own for item in row["processes"]),
            "clean_restart_passes": sum(row["replay_ok"] for row in own),
            "isolated_runtime_passes": sum(bool(row["native_evidence"]) for row in own),
        }
    return result


def audit(output):
    rows = [json.loads(line) for line in (output / "cases.jsonl").read_text().splitlines()]
    expected = {(arm, task, condition) for arm in ["dbos", "epochgate"]
                for task in TASKS for condition in CONDITIONS}
    cells = [(row["arm"], row["task"], row["condition"]) for row in rows]
    assert len(cells) == 42 and set(cells) == expected
    meta = json.loads((output / "metadata.json").read_text())
    for name, digest in meta["source_sha256"].items():
        assert hashlib.sha256((HERE / name).read_bytes()).hexdigest() == digest
    effects = 0
    for row in rows:
        root = Path(row["case_dir"])
        result = json.loads((root / "result.json").read_text())
        fresh = score(target_snapshot(root), row["task"], row["condition"], result["output"])
        assert fresh["correct"] and row["score"]["correct"]
        proof = native_evidence(root, row["arm"], len(CONDITIONS[row["condition"]]))
        assert proof == row["native_evidence"] and row["replay_ok"]
        for item, fault in zip(row["processes"], CONDITIONS[row["condition"]]):
            assert item["confirmed_kill"] and item["marker"]["point"] == fault
        effects += fresh["accepted_effects"]
    totals = summary(rows)
    assert totals == json.loads((output / "summary.json").read_text())
    evidence = {"audit_passed": True, "cells": 42, "accepted_effects": effects, "summary": totals}
    (output / "audit.json").write_text(json.dumps(evidence, indent=2))
    return evidence


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    root = args.output.resolve()
    if args.audit:
        print(json.dumps(audit(root), indent=2))
        return
    root.mkdir(parents=True, exist_ok=False)
    names = ["common.py", "dbos_worker.py", "epochgate_worker.py", "run.py", "protocol.md"]
    meta = {"created_at": datetime.now().astimezone().isoformat(),
            "source_sha256": {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest() for name in names}}
    (root / "metadata.json").write_text(json.dumps(meta, indent=2))
    rows = []
    tasks = ["travel"] if args.smoke else TASKS
    conditions = ["lost_first_receipt", "revoke_after_first"] if args.smoke else CONDITIONS
    for task in tasks:
        for condition in conditions:
            for arm in ["dbos", "epochgate"]:
                row = run_case(root / f"{task}-{condition}-{arm}", arm, task, condition)
                rows.append(row)
                with (root / "cases.jsonl").open("a") as handle:
                    handle.write(json.dumps(row) + "\n")
                print(f"{task}/{condition}/{arm}: {row['score']}; {row['native_evidence']}", flush=True)
    (root / "summary.json").write_text(json.dumps(summary(rows), indent=2))
    print(json.dumps(summary(rows), indent=2))
    if any(not row["score"]["correct"] for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
