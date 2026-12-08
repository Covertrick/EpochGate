"""Bounded before/after development runs from the same saved native checkpoints.

This runner never sees hidden evaluator answers until each continuation ends.
All revisions share one durable monetary budget. Existing evidence is untouched.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from budget import BudgetClient
from live import dump, fingerprint


def load_runner(path, label):
    spec = importlib.util.spec_from_file_location("feedback_" + label, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--runner", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--slots", nargs="+", required=True)
    parser.add_argument("--repetition", type=int, default=1)
    parser.add_argument("--cap", type=float, default=3)
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--cohort", default="development")
    parser.add_argument("--native-root", type=Path, default=Path("/tmp/epochgate-appworld-pilot-20261204"))
    parser.add_argument("--historical-root", type=Path, default=Path("/tmp/epochgate-obligation-live-20261204"))
    parser.add_argument("--episodes", type=Path,
                        default=Path("/tmp/epochgate-obligation-goal-fix-20261204/episodes.protected.json"))
    parser.add_argument("--facts", type=Path,
                        default=Path("/tmp/epochgate-obligation-public-reads-r2-20261204/public_evidence.protected.json"))
    args = parser.parse_args()
    for key, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, key, value.resolve())
    root = args.session.resolve()
    runner_path = args.runner.resolve()
    root.mkdir(exist_ok=True, parents=True)
    snapshot = root / "frozen" / (args.revision + ".py")
    if snapshot.exists():
        assert snapshot.read_bytes() == runner_path.read_bytes(), "Revision source changed; use a new label"
    else:
        snapshot.parent.mkdir(exist_ok=True)
        shutil.copy2(runner_path, snapshot)
    module = load_runner(snapshot, args.revision)
    # Frozen source is outside the repository; resolve live.py's runtime imports
    # using the import path established by the current runner above.
    historical = args.historical_root
    episodes = json.loads(args.episodes.read_text()) if not args.cases else []
    facts = json.loads(args.facts.read_text()) if not args.cases else {}
    os.chdir(args.native_root)
    from freezegun.api import real_perf_counter
    client = BudgetClient(root / "model", cap=args.cap)
    if not (root / "balance_before.json").exists():
        dump(root / "balance_before.json", client.balance())
    output = root / (("" if args.cohort == "development" else args.cohort + "_")
                     + f"{args.revision}_rep{args.repetition}")
    output.mkdir(exist_ok=True)
    rows = []
    cases = json.loads(args.cases.resolve().read_text()) if args.cases else None
    for slot in args.slots:
        if cases is not None:
            case = next(c for c in cases if c["episode"]["slot"] == slot)
            episode = copy.deepcopy(case["episode"])
            plan, public = case["plan"], case["facts"]
            checkpoint = Path(case["checkpoint"])
            if not checkpoint.exists():
                checkpoint = args.cases.parent / episode["task_id"] / "checkpoint"
            assert fingerprint(checkpoint) == case["checkpoint_sha256"]
            prefix = case["prefix"]
        else:
            episode = copy.deepcopy(next(e for e in episodes if e["slot"] == slot))
            old = historical / ("boundary_" + slot)
            plan, public = json.loads((old / "plan.protected.json").read_text()), facts[slot]
            checkpoint = old / "checkpoint"
            prefix = [{"tool": r["tool"], "arguments": {k: v for k, v in r["arguments"].items()
                                                        if "token" not in k},
                       "result": module.compact(r.get("result"))}
                      for r in json.loads((old / "prefix.protected.json").read_text())]
        episode["slot"] = f"{args.revision}_r{args.repetition}_{slot}"
        result_file = output / (episode["slot"] + "_obligation_binding") / "result.json"
        if result_file.exists():
            row = json.loads(result_file.read_text())
        else:
            row = module.run_one(
                episode, "obligation_binding", plan, public, checkpoint, fingerprint(checkpoint),
                prefix, client, output, (real_perf_counter,))
            row.update(original_slot=slot, revision=args.revision, repetition=args.repetition,
                       cohort=args.cohort,
                       runner_sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest())
            dump(result_file, row)
        rows.append(row)
        dump(output / "results.json", [json.loads(p.read_text()) for p in sorted(output.glob("*/result.json"))])
        print(json.dumps(row), flush=True)
        if row.get("stop") in {"cost_cap", "run_error"}:
            break
    dump(root / "balance_after.json", client.balance())
    dump(root / "budget_status.json", {
        "used_upper_bound_cny": client.used, "pending_upper_bound_cny": client.pending,
        "cap_cny": client.cap, "events": len(client.events)})


if __name__ == "__main__":
    main()
