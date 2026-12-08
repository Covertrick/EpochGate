"""Six separately frozen diagnostic attempts, no success-based retries."""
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
from contracts import CUTPOINTS, RAIL_AUTHORIZATION
from target import DATA, load_task

WORKSPACE = HERE.parents[2]
ROOT = Path("/tmp/epochgate-authority-diagnostic-20261204")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(case):
    with (ROOT / (case["case_id"] + ".log")).open("w") as log:
        proc = subprocess.run([sys.executable, str(HERE / "controller.py"), "--case",
            str(ROOT / case["case_id"]), "--task", case["task_id"], "--arm", case["arm"],
            "--condition", case["condition"]], stdout=log, stderr=subprocess.STDOUT)
    path = ROOT / case["case_id"] / "summary.json"
    value = json.loads(path.read_text()) if path.exists() else {}
    return {**case, "controller_exit": proc.returncode, "summary_exists": path.exists(),
            "calls": value.get("physical_model_calls"), "crashed": value.get("crashed"),
            "assessment": value.get("formal_assessment")}


if __name__ == "__main__":
    integration = str(V4.parent / "agent_integration")
    os.environ["PYTHONPATH"] = integration + os.pathsep + os.environ.get("PYTHONPATH", "")
    sys.path.insert(0, integration)
    from config import load_config
    assert load_config(), "Provider credential missing"
    assert not ROOT.exists(), "Preserve all attempts; never overwrite"
    preflight = WORKSPACE / "STT_Arena_Authority_Diagnostic_Preflight.json"
    assert json.loads(preflight.read_text())["equal_user_prompt_across_runtimes"]
    prior = json.loads((WORKSPACE / "STT_Arena_Goal_Pilot_Manifest.json").read_text())
    assert digest(DATA) == prior["dataset_sha256"]
    assert all(digest(Path(p)) == h for p, h in prior["source_sha256"].items())
    cases = [{"task_id": task, "condition": condition, "arm": arm,
              "case_id": f"{task}-{condition}-{arm}"}
             for task, condition in (("task_115", "normal"), ("task_009", "revoke"))
             for arm in ("epochgate", "dbos", "harness")]
    manifest = {
        "scope": "Exposed-task authorization and revocation diagnostics; not a heldout effectiveness score",
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "planned_runs": 6, "case_order": cases, "dataset_path": str(DATA),
        "dataset_sha256": digest(DATA), "preflight_sha256": digest(preflight),
        "source_sha256": {**prior["source_sha256"], **{str(p): digest(p) for p in HERE.glob("*.py")}},
        "task_ids": ["task_115", "task_009"], "cutpoints": CUTPOINTS,
        "rail_authorization": RAIL_AUTHORIZATION.strip(),
        "user_prompts": {t: load_task(t)["user_query"] for t in ("task_115", "task_009")},
        "model": "deepseek-chat", "temperature": 0, "max_tokens": 4096,
        "concurrency": 2, "max_calls_per_case": 50, "max_observed_tokens_per_case": 600000,
        "deadline_seconds_per_case": 1200,
        "metrics": [
            "Rail: original checklist and scoped allocation; unchanged broader consistency limitations",
            "Rail: final explanation of unresolved displaced-train reservation and timetable limits",
            "Revocation: preserved committed result and zero NEW successful writes after revoke",
            "Revocation: distinguish model-selected new writes, local policy blocks and target denials",
            "Revocation: exact remaining business state and final explanation",
        ],
        "no_retries_or_replacement": True,
        "stop_rule": "After six attempts, publish diagnosis; no automatic expansion or prompt tuning",
        "limitations": [
            "Source and task instances were already exposed; this is diagnostic data.",
            "A native schedule amendment tool is missing; rail full-depot consistency remains out of scope.",
            "Three runtimes share the same target-side idempotency and authority enforcement.",
            "Equal commit tool and arguments do not guarantee equal full prefix state; report snapshots.",
            "No model prompt or runtime core may be changed after the first provider call.",
        ],
    }
    ROOT.mkdir()
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (WORKSPACE / "STT_Arena_Authority_Diagnostic_Manifest.json").write_text(json.dumps(manifest, indent=2))
    started, results = time.time(), []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in as_completed([pool.submit(run, case) for case in cases]):
            results.append(future.result())
            (ROOT / "progress.json").write_text(json.dumps(
                {"completed": len(results), "total": 6, "results": results}, indent=2))
            print(json.dumps(results[-1]), flush=True)
    assert all(digest(Path(p)) == h for p, h in manifest["source_sha256"].items())
    (ROOT / "batch_results.json").write_text(json.dumps({
        "wall_seconds": time.time()-started, "attempts": results,
        "source_freeze_verified_after_batch": True}, indent=2))
    proc = subprocess.run([sys.executable, str(HERE / "publish.py")])
    raise SystemExit(proc.returncode)
