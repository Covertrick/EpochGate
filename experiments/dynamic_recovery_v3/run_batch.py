"""Bounded case parallelism; separate processes and targets for every arm."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from controller import run_case
from contracts import HELD_OUT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["dev", "pilot"], required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scenarios", nargs="+", default=["normal", "after", "revoke", "change"])
    args = parser.parse_args()
    tasks = ("task_001",) if args.phase == "dev" else HELD_OUT
    if args.phase == "pilot":
        from freeze import verify
        manifest = json.loads((args.out.parent / "freeze.json").read_text())
        verify(manifest)
        assert tasks == tuple(manifest["task_ids"])
        assert args.scenarios == manifest["scenarios"]
    args.out.mkdir(parents=True, exist_ok=True)
    cases = [(task, arm, scenario) for task in tasks for scenario in args.scenarios
             for arm in ("epochgate", "dbos", "harness")]

    def execute(case):
        task, arm, scenario = case
        root = args.out / f"{task}_{scenario}_{arm}"
        try:
            return run_case(root, task, arm, scenario)
        except Exception as exc:
            # A controller failure is retained, not silently omitted/replaced.
            value = {"task_id": task, "arm": arm, "scenario": scenario,
                     "controller_error": f"{type(exc).__name__}: {exc}"}
            (root / "controller_error.json").write_text(json.dumps(value, indent=2))
            print(json.dumps(value), flush=True)
            return value

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(execute, cases))
    (args.out / "batch.json").write_text(json.dumps(results, indent=2))
    print(json.dumps({"phase": args.phase, "assigned": len(cases),
                      "summaries": len(results), "output": str(args.out)}), flush=True)


if __name__ == "__main__":
    main()
