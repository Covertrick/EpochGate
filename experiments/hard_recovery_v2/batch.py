"""Six predeclared diagnostic attempts; no retries or task replacement."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from bridge import HERE, HARD, V4
from target import DATA, load_task, canonical

ROOT = Path("/tmp/epochgate-hard-output-diagnostic-20261203")
WORKSPACE = HERE.parents[2]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(item):
    with (ROOT / (item["case_id"] + ".log")).open("w") as log:
        p = subprocess.run([sys.executable, str(HERE / "controller.py"), "--case",
            str(ROOT / item["case_id"]), "--task", item["task_id"], "--arm", item["arm"],
            "--condition", "normal"], stdout=log, stderr=subprocess.STDOUT)
    summary = ROOT / item["case_id"] / "summary.json"
    return {**item, "controller_exit": p.returncode, "summary_exists": summary.exists()}


if __name__ == "__main__":
    assert not ROOT.exists(), "Never overwrite or repeat a diagnostic batch"
    for name in ("worker", "target", "harness_worker", "controller"):
        p = subprocess.run([sys.executable, str(HERE / (name+".py")), "--help"],
                           capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
    cases = [{"task_id": task, "arm": arm, "condition": "normal",
              "case_id": f"{task}-normal-{arm}"}
             for task, arms in (("task_081", ("epochgate", "dbos", "harness")),
                                ("task_030", ("dbos", "harness", "epochgate"))) for arm in arms]
    old = json.loads((WORKSPACE / "STT_Arena_Hard_Recovery_Manifest.json").read_text())
    assert digest(DATA) == old["dataset_sha256"]
    assert all(digest(Path(p)) == h for p,h in old["source_sha256"].items())
    paths = list(HERE.glob("*.py"))
    manifest = {**old, "scope": "Six exposed-task output-budget diagnostic attempts; not a new heldout evaluation",
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "planned_runs": 6, "task_ids": ["task_081","task_030"], "case_order": cases,
        "max_tokens": 4096, "changes": ["Increase per-call output limit equally", "Common concise-action guidance"],
        "causal_limit": "Both budget and guidance change; cannot isolate their individual effects",
        "source_sha256": {**old["source_sha256"], **{str(p): digest(p) for p in paths}}}
    ROOT.mkdir()
    (ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (WORKSPACE / "STT_Arena_Hard_Output_Diagnostic_Manifest.json").write_text(json.dumps(manifest, indent=2))
    start = time.time()
    results = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in as_completed([pool.submit(run, x) for x in cases]):
            results.append(future.result())
            (ROOT / "progress.json").write_text(json.dumps(
                {"completed":len(results),"total":6,"results":results},indent=2))
            print(json.dumps(results[-1]), flush=True)
    assert all(digest(Path(p)) == h for p,h in manifest["source_sha256"].items())
    (ROOT / "batch_results.json").write_text(json.dumps(
        {"wall_seconds":time.time()-start,"attempts":results,"source_freeze_verified_after_batch":True},indent=2))
