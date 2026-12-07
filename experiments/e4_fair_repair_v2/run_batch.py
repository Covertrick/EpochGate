"""Run a frozen E4 batch in isolated target databases and worker processes."""
import argparse
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from time import perf_counter

from runtime.effect_sink import EffectSink, canonical, digest
from runtime.fault_controller import CUT_EXIT
from scenario_manifest.cases import build
from scoring.outcome_contract import score

ROOT = Path(__file__).resolve().parent
ARMS = ("direct", "commit_only", "full")
FROZEN = ("run_batch.py", "runtime/fault_controller.py", "runtime/effect_sink.py", "runtime/worker.py",
          "scenario_manifest/cases.py", "scoring/outcome_contract.py", "verify_batch.py", "test_acceptance.py", "PROTOCOL.md")


def write_rows(path, rows):
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_jsonl(path, rows):
    path.write_text("".join(canonical(row) + "\n" for row in rows), encoding="utf-8")


def hashes(case):
    return {f"{key}_sha256": digest(case[key]) for key in ("proposal", "world", "authority", "plan", "budget")}


def freeze(batch, cases):
    manifest = ROOT / "scenario_manifest" / f"{batch}.jsonl"
    stamp = ROOT / "scenario_manifest" / f"{batch}_freeze.json"
    code = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in FROZEN}
    current = {"batch": batch, "cases_sha256": digest(cases), "case_count": len(cases), "code_sha256": code}
    if stamp.exists():
        if json.loads(stamp.read_text(encoding="utf8")) != current:
            raise SystemExit("Frozen protocol or inputs changed.")
        if [json.loads(line) for line in manifest.read_text(encoding="utf8").splitlines()] != cases:
            raise SystemExit("Frozen manifest changed.")
    else:
        write_jsonl(manifest, cases)
        stamp.write_text(json.dumps(current, indent=2) + "\n", encoding="utf8")


def execute(case, arm, path):
    sink = EffectSink(path)
    started = perf_counter()
    recovery_ms = None
    try:
        sink.initialize(case)
        cut_at = None
        budget = case["budget"]
        deadline = started + budget["wall_seconds"]
        for attempt in range(1, 2 + min(budget["restarts"], budget["retries"])):
            remaining = deadline - perf_counter()
            if remaining <= 0:
                break
            sink.record("worker_start", attempt, elapsed_ms=round(1000 * (perf_counter() - started), 3))
            process = subprocess.Popen([sys.executable, "-B", "-m", "runtime.worker", str(path), arm, str(attempt)],
                                       cwd=ROOT)
            try:
                code = process.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                code = None
            cut = code == CUT_EXIT and any(e["kind"] == "external" and e["attempt_id"] == attempt
                                           and e["event"]["action"] == "cut" for e in sink.journal())
            observed = perf_counter()
            sink.record("worker_exit", attempt, pid=process.pid, returncode=code, crash_confirmed=cut,
                        elapsed_ms=round(1000 * (observed - started), 3))
            if cut:
                cut_at = observed
            else:
                if cut_at is not None:
                    recovery_ms = round(1000 * (observed - cut_at), 3)
                break
        events = sink.journal()
        ending = sink.world()
        return score(events, ending, case["proposal"]), events, ending, recovery_ms, round(1000 * (perf_counter() - started), 3)
    finally:
        sink.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("batch", choices=("pilot", "formal"))
    args = parser.parse_args()
    batch = args.batch
    if batch == "formal":
        from verify_batch import verify
        verify("pilot")
    cases = build(batch)
    freeze(batch, cases)
    output = ROOT / batch
    ledgers = output / "ledgers"
    ledgers.mkdir(exist_ok=False)
    rows, journal, effects = [], [], []
    for index, case in enumerate(cases):
        offset = index % len(ARMS)
        for arm in ARMS[offset:] + ARMS[:offset]:
            name = case["cluster"] + "--" + arm
            path = ledgers / (name + ".sqlite")
            outcome, events, end, recovery_ms, duration_ms = execute(case, arm, path)
            ids = {"cluster": case["cluster"], "arm": arm}
            rows.append(dict(**ids, task=case["task"], scenario=case["scenario"], **hashes(case), **outcome,
                             terminal_state=end["target"], business_state=end["business"], run_epoch=end["run_epoch"],
                             resource_version=end["resource_version"], sink_version=end["sink_version"],
                             recovery_ms=recovery_ms, duration_ms=duration_ms, ledger=path.relative_to(output).as_posix()))
            journal.extend(dict(**ids, **event) for event in events)
            effects.extend(dict(**ids, **event) for event in events if event["kind"] == "effect")
        if (index + 1) % 10 == 0:
            print(f"{batch}: {index + 1}/{len(cases)} clusters", flush=True)
    write_rows(output / "results.csv", rows)
    write_jsonl(output / "journal.jsonl", journal)
    write_jsonl(output / "effect_events.jsonl", effects)


if __name__ == "__main__":
    main()

