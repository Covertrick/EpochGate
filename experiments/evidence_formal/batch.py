"""Freeze and execute every authorized case exactly once."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from bridge import HERE
from contracts import TASKS, CUTPOINTS
from target import DATA, load_task

WS = HERE.parents[2]
ROOT = Path("/tmp/epochgate-evidence-formal-20261204-r1")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(case):
    with (ROOT / (case["case_id"] + ".log")).open("w") as log:
        proc = subprocess.run([sys.executable, str(HERE / "controller.py"),
            "--case", str(ROOT / case["case_id"]), "--task", case["task_id"],
            "--arm", case["arm"], "--condition", case["condition"]],
            stdout=log, stderr=subprocess.STDOUT)
    path = ROOT / case["case_id"] / "summary.json"
    value = json.loads(path.read_text()) if path.exists() else {}
    return {**case, "controller_exit": proc.returncode, "summary_exists": path.exists(),
            "calls": value.get("physical_model_calls"), "crashed": value.get("crashed"),
            "assessment": value.get("formal_assessment"),
            "infrastructure_error": value.get("infrastructure_error")}


if __name__ == "__main__":
    integration = str(HERE.parent / "agent_integration")
    os.environ["PYTHONPATH"] = integration + os.pathsep + os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.path.insert(0, integration)
    from config import load_config
    assert load_config(), "Provider credential missing"
    assert not ROOT.exists(), "Never overwrite prior attempts"
    preflight = WS / "EpochGate_Evidence_Formal_Preflight.json"
    transport = WS / "EpochGate_Evidence_Formal_Transport_Check.json"
    protocol = WS / "EpochGate_Evidence_Formal_Protocol.md"
    audit = json.loads(preflight.read_text())
    assert audit["real_model_calls"] == 0 and audit["passed"] >= 130
    assert json.loads(transport.read_text())["passed"] >= 7
    assert digest(DATA) == audit["upstream"]["dataset_sha256"]
    previous = {**audit["prior_source_sha256"], **audit["evidence_adapter_sha256"]}
    assert all(digest(Path(p)) == h for p,h in previous.items())
    cases = []
    for idx, condition in enumerate(("normal", "after", "change")):
        arms = ["epochgate", "dbos", "harness"]
        arms = arms[idx:] + arms[:idx]
        for task in TASKS:
            for arm in arms:
                cases.append({"task_id": task, "condition": condition, "arm": arm,
                              "case_id": f"{task}-{condition}-{arm}"})
    manifest = {
        "scope": "18 real-Agent attempts on two source-qualified hard tasks; scoped supported-state endpoint",
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "planned_runs": len(cases), "case_order": cases, "root": str(ROOT),
        "dataset_path": str(DATA), "dataset_sha256": digest(DATA),
        "preflight_sha256": digest(preflight), "transport_sha256": digest(transport),
        "protocol_sha256": digest(protocol),
        "source_sha256": {**previous, **{str(p): digest(p) for p in HERE.glob("*.py")}},
        "user_prompts": {t: load_task(t)["user_query"] for t in TASKS},
        "cutpoints": CUTPOINTS, "model": "deepseek-chat", "temperature": 0, "max_tokens": 4096,
        "concurrency": 2, "max_calls_per_case": 50, "max_observed_tokens_per_case": 600000,
        "business_calls_per_case": 144, "total_tool_calls_per_case": 192,
        "deadline_seconds_per_case": 1200, "no_retries_or_replacement": True,
        "full_user_goal_claim": False,
        "stop_rule": "After 18 attempts publish all results; no automatic tuning or expansion.",
    }
    ROOT.mkdir()
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (WS / "EpochGate_Evidence_Formal_Manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps({"status": "frozen", "cases": len(cases), "root": str(ROOT)}), flush=True)
    started, results = time.time(), []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in as_completed([pool.submit(run, case) for case in cases]):
            results.append(future.result())
            (ROOT / "progress.json").write_text(json.dumps({
                "completed": len(results), "total": len(cases), "attempts": results}, indent=2))
            print(json.dumps(results[-1]), flush=True)
    unchanged = all(digest(Path(p)) == h for p,h in manifest["source_sha256"].items())
    output = {"wall_seconds": time.time()-started, "attempts": results,
              "source_freeze_verified_after_batch": unchanged}
    (ROOT / "batch_results.json").write_text(json.dumps(output, indent=2))
    (WS / "EpochGate_Evidence_Formal_Raw_Results.json").write_text(json.dumps(output, indent=2))
    print(json.dumps({"status": "complete", "attempts": len(results),
                      "source_freeze_verified": unchanged}), flush=True)
    raise SystemExit(0 if unchanged else 2)
