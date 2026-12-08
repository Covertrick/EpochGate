"""One frozen attempt per case, concurrency two, periodic status output."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import subprocess
import sys
import time
from audit import MANIFEST, verify
from bridge import HERE


def run(root, item):
    command = [sys.executable, str(HERE / "controller.py"), "--case", str(root / item["case_id"]),
               "--task", item["task_id"], "--arm", item["arm"], "--condition", item["condition"]]
    with (root / (item["case_id"] + ".log")).open("w") as log:
        p = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
    path = root / item["case_id"] / "summary.json"
    summary = json.loads(path.read_text()) if path.exists() else {}
    return {**item, "controller_exit": p.returncode, "summary_exists": bool(summary),
            "physical_model_calls": summary.get("physical_model_calls"),
            "assessment": summary.get("formal_assessment"),
            "infrastructure_error": summary.get("infrastructure_error")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text())
    verify(manifest)
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2))
    started = time.time()
    results = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, root, item) for item in manifest["case_order"]]
        for f in as_completed(futures):
            value = f.result()
            results.append(value)
            (root / "progress.json").write_text(json.dumps(
                {"completed": len(results), "total": 36, "results": results}, indent=2))
            print(json.dumps(value), flush=True)
    verify(manifest)
    (root / "batch_results.json").write_text(json.dumps(
        {"wall_seconds": time.time()-started, "attempts": results,
         "source_freeze_verified_after_batch": True}, indent=2))
