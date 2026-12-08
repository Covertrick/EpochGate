"""Six exposed-task runs, three concurrent processes, no hidden-task access."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def run(root, condition, arm):
    log = root / f"{condition}-{arm}.log"
    with log.open("w") as handle:
        result = subprocess.run([sys.executable, str(HERE / "controller.py"), "--out",
            str(root / condition), "--arms", arm, "--condition", condition],
            stdout=handle, stderr=subprocess.STDOUT)
    return {"condition": condition, "arm": arm, "exit": result.returncode, "log": str(log)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    all_results = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for condition in ("normal", "pending_change"):
            futures = [pool.submit(run, root, condition, arm)
                       for arm in ("epochgate", "dbos", "harness")]
            results = [f.result() for f in futures]
            all_results.extend(results)
            print(json.dumps(results), flush=True)
            if any(r["exit"] != 0 for r in results):
                break
    (root / "batch_results.json").write_text(json.dumps(all_results, indent=2))
    raise SystemExit(int(any(r["exit"] != 0 for r in all_results)))
