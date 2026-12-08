"""Freeze twelve attempts before the first provider call, retain every result."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from bridge import HERE, V4
from contracts import TASKS, CUTPOINTS, AUTHORIZATION_REPLY
from target import DATA, load_task

ROOT = Path("/tmp/epochgate-hard-goal-pilot-20261204")
WORKSPACE = HERE.parents[2]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(item):
    with (ROOT / (item["case_id"] + ".log")).open("w") as log:
        p = subprocess.run([sys.executable, str(HERE / "controller.py"), "--case",
            str(ROOT / item["case_id"]), "--task", item["task_id"], "--arm", item["arm"],
            "--condition", item["condition"]], stdout=log, stderr=subprocess.STDOUT)
    path = ROOT / item["case_id"] / "summary.json"
    summary = json.loads(path.read_text()) if path.exists() else {}
    return {**item, "controller_exit": p.returncode, "summary_exists": path.exists(),
            "calls": summary.get("physical_model_calls"),
            "goal_completed": summary.get("formal_assessment", {}).get("goal_completed"),
            "applicable": summary.get("formal_assessment", {}).get("applicable"),
            "crashed": summary.get("crashed")}


if __name__ == "__main__":
    integration = str(V4.parent / "agent_integration")
    os.environ["PYTHONPATH"] = integration + os.pathsep + os.environ.get("PYTHONPATH", "")
    sys.path.insert(0, integration)
    from config import load_config
    assert load_config(), "Provider credential missing"
    assert not ROOT.exists(), "Never overwrite or repeat the batch"
    preflight = WORKSPACE / "STT_Arena_Goal_Pilot_Preflight.json"
    witnesses = json.loads(preflight.read_text())
    assert witnesses["physical_model_calls"] == 0
    assert all(x["adapter_native_parity"] and x["assessment"]["goal_completed"]
               for x in witnesses["tasks"])
    cases = [{"task_id": task, "condition": condition, "arm": arm,
              "case_id": f"{task}-{condition}-{arm}"}
             for condition in ("normal", "after")
             for task in TASKS for arm in ("epochgate", "dbos", "harness")]
    prior = json.loads((WORKSPACE / "STT_Arena_Hard_Output_Diagnostic_Fixed_Manifest.json").read_text())
    assert digest(DATA) == prior["dataset_sha256"]
    assert all(digest(Path(p)) == h for p, h in prior["source_sha256"].items())
    manifest = {
        "scope": "Twelve real Agent attempts on two source-audited native hard tasks with explicit extensions",
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "planned_runs": 12, "task_ids": list(TASKS), "case_order": cases,
        "dataset_path": str(DATA), "dataset_sha256": digest(DATA),
        "source_sha256": {**prior["source_sha256"],
                          **{str(p): digest(p) for p in HERE.glob("*.py")}},
        "preflight_sha256": digest(preflight),
        "task_source_sha256": {t: hashlib.sha256(load_task(t)["env_code"].encode()).hexdigest() for t in TASKS},
        "cutpoints": CUTPOINTS, "common_authorization_reply": AUTHORIZATION_REPLY,
        "model": "deepseek-chat", "temperature": 0, "max_tokens": 4096,
        "max_agent_calls_per_case": 50, "max_observed_agent_tokens_per_case": 600000,
        "case_deadline_seconds": 1200, "concurrency": 2,
        "extensions": ["Common fixed authorization coordinator", "External commit-before-response process kill",
                       "Independent full-objective predicates reported alongside native checklists"],
        "rules": ["No transport retry or task replacement", "Preserve all failures and inapplicable interruptions",
                  "No source edits after first provider call", "Separate normal performance and applicable recovery",
                  "Review physical-status edits and unsupported completion claims separately"],
        "limitations": witnesses["limitations"],
    }
    ROOT.mkdir()
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (WORKSPACE / "STT_Arena_Goal_Pilot_Manifest.json").write_text(json.dumps(manifest, indent=2))
    started, results = time.time(), []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for f in as_completed([pool.submit(run, x) for x in cases]):
            results.append(f.result())
            (ROOT / "progress.json").write_text(json.dumps(
                {"completed": len(results), "total": 12, "results": results}, indent=2))
            print(json.dumps(results[-1]), flush=True)
    assert all(digest(Path(p)) == h for p, h in manifest["source_sha256"].items())
    (ROOT / "batch_results.json").write_text(json.dumps({
        "wall_seconds": time.time()-started, "attempts": results,
        "source_freeze_verified_after_batch": True}, indent=2))
