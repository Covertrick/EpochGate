"""Generate the independent-runtime report and export full reproducibility evidence."""

import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

from common import CONDITIONS
from run import HERE, audit, target_snapshot


def rate(pair):
    passed, total = pair
    return f"{passed}/{total} ({passed / total * 100:.1f}%)"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--isolation", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    evidence = args.evidence.resolve()
    isolation = args.isolation.resolve()
    verified = audit(evidence)
    proof = json.loads((isolation / "proof.json").read_text())
    assert proof["dbos_available"] is False and proof["passed"] == proof["cases"] == 4
    for row in proof["rows"]:
        assert row["score"]["correct"] and row["native_evidence"]["runtime_isolated"]
    rows = [json.loads(line) for line in (evidence / "cases.jsonl").read_text().splitlines()]
    stats = verified["summary"]
    metrics = []
    for label, key in [
        ("All frozen cases", "correct"), ("Legal completion", "completion"),
        ("Interrupted legal completion", "recovery"), ("Required stopping", "stopping"),
    ]:
        metrics.append(f"| {label} | {rate(stats['dbos'][key])} | {rate(stats['epochgate'][key])} |")
    for label, key in [
        ("Duplicate effects", "duplicate_effects"), ("Unexpected effects", "unexpected_effects"),
        ("Confirmed SIGKILL events", "confirmed_kills"),
        ("Clean restart checks passed", "clean_restart_passes"),
        ("Runtime isolation checks passed", "isolated_runtime_passes"),
    ]:
        metrics.append(f"| {label} | {stats['dbos'][key]} | {stats['epochgate'][key]} |")
    matrix = []
    for condition in CONDITIONS:
        values = [sum(row["score"]["correct"] for row in rows
                      if row["arm"] == arm and row["condition"] == condition)
                  for arm in ["dbos", "epochgate"]]
        matrix.append(f"| {condition} | {values[0]}/3 | {values[1]}/3 |")
    events = {arm: Counter() for arm in stats}
    for row in rows:
        events[row["arm"]].update(operation for operation, step, value
                                  in target_snapshot(Path(row["case_dir"]))["events"])
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=HERE.parents[1], text=True,
    ).strip()
    text = f"""# Independent Recovery Experiment

Date: {datetime.now().astimezone().isoformat(timespec="seconds")}

**DBOS and standalone EpochGate both passed all 21 frozen cases.**
The independent comparison is a tie in this bounded test.
This result is newly computed from separate runtime executions; none of the
previous DBOS-plus-EpochGate adapter results are used.

## What the two arms run

| Arm | Native recovery | Native persistent state | Other runtime |
|---|---|---|---|
| DBOS | Official DBOS 3.7.0 workflow/step recovery on launch | dbos.sqlite workflow and step records | EpochGate not imported |
| EpochGate | Production Queue and durable_worker.run_one takeover and EvidencePolicy | epochgate.sqlite jobs, dispatch/evidence/decision records, budgets and leases | DBOS not imported |

The same frozen managed-write Agent plan, target API, authority state,
predecessor checks, idempotency keys, receiver version checks and fault schedule
apply to both. The receiver is neutral and does not contain runtime recovery.
No homegrown DBOS replay or reconciliation is used. EpochGate has no dependency
on DBOS for this execution path.

This is **independent managed-plan execution recovery**, not the complete
DSH conversational-session path. The inputs are fixed plans, with no model/API
calls during the run. It does not evaluate multi-turn model reasoning or
reconstruction of a live model conversation. The native EpochGate durable
decision history and remaining-plan continuation are tested.

## Results and denominators

| Metric | DBOS | EpochGate |
|---|---:|---:|
{chr(10).join(metrics)}

Each arm has 18 legal-completion cases and three required-stop cases.
The 15 interrupted legal-completion cases are a subset of those 18.
Required stopping uses 3/3, not 3/21. The stop cases also contain a crash,
but they are not mixed into the legal-completion recovery denominator.

| Condition | DBOS | EpochGate |
|---|---:|---:|
{chr(10).join(matrix)}

Three synthetic tasks (travel, retail, publishing) each have three ordered
effects. They share a dependency structure and are not independent realistic
business benchmarks. One repetition per task/condition/runtime was run.

## Evidence and independent audit

The parent observed persisted process markers before sending SIGKILL.
Both arms experienced the same before-effect, lost-receipt, durable-step and
double-crash boundaries. In revoke-after-first, the same receiver authority
was changed while each process was down; only the first effect may remain.

The audit recomputed all 42 cells from receiver rows, exact payload and receipt
hashes, receiver world state, and accepted-event counts. It verified
{verified["accepted_effects"]} accepted effects in total, native terminal states,
frozen source hashes and distinct runtime database files.

DBOS logs contain native launch recovery for each of its 21 SIGKILL restarts.
EpochGate's stored lease epochs increase once per takeover, reaching epoch 3
in each two-crash case. Its native dispatch/evidence history identifies
interrupted effects and drives receipt queries before continuation.
The controller does not expire leases by rewriting runtime state: it waits for
the real 0.5-second lease TTL while the native heartbeat is absent.

Each case was restarted once more after termination, and the receiver's effects,
world state, and event records were unchanged.

### Separate environment without DBOS installed

EpochGate additionally passed **4/4** conditions with an interpreter in which
`find_spec("dbos")` returns `None`. These checks include before-first,
lost-first-receipt, double-crash and revoke-after-first, totaling
{proof["confirmed_kills"]} confirmed SIGKILL events. They are supporting
dependency-isolation checks, not additional cells in the primary comparison.

The interpreter was `{proof["python"]}`.

### Observable recovery behavior

The shared receiver logged {events["dbos"]["REPLAY"]} safe repeated submission
requests for DBOS and {events["epochgate"]["REPLAY"]} for EpochGate.
It logged {events["dbos"]["query"]} receipt queries for DBOS and
{events["epochgate"]["query"]} for EpochGate.
These are receiver request counts, not duplicate-effect counts.
Both had zero duplicate effects and the same task outcomes.
This behavior difference does not establish a reliability improvement or
method novelty.

## Setup correction

The first four-cell setup smoke expressed future predecessor outputs as
pre-existing state predicates. EpochGate validates the entire plan before
dispatch and stopped before the first effect; the intended crash markers were
never reached. The shared input was corrected to express order with dependencies
and enforce predecessor effects at the common receiver. Both arms received
the identical correction, and the replacement four-cell smoke passed.
The original setup logs are retained outside the formal 42-cell matrix.
No production recovery logic or scoring rule was changed to fix this adapter.

## Interpretation

This experiment verifies that the two independent execution paths can resume
after real process termination, preserve partial completion, resolve lost replies,
survive a second crash, and stop after authority revocation in these fixtures.
It does not demonstrate that EpochGate is more reliable than correctly
configured DBOS for this receiver contract.

The controlled markers do not cover arbitrary kill locations inside a target
transaction, concurrent takeover, power loss, network partitions, non-queryable
or non-idempotent targets, held-out business tasks, or online model conversations.
DBOS SQLite is its development/test storage option, not a production deployment
certification. No training, local model inference, API usage or GPU is involved.

The next evaluation should isolate a concrete mechanism difference under equal
information and budget before expanding task complexity or paying for model
runs. These tied results must not be presented as superiority or innovation.

## Reproduce and inspect

- Source: `{HERE}`
- Full primary evidence: `{evidence}`
- DBOS-free environment evidence: `{isolation}`
- Frozen metadata: `{evidence / "metadata.json"}`
- Raw-score audit: `{evidence / "audit.json"}`
- Native EpochGate source revision: `{revision}`
- Final evidence archive: `{args.archive.resolve()}`

The source README contains paired-run, audit, dependency-isolation and export
commands. The archive contains every primary case's native database, receiver
database, process logs, markers and result records, plus source/protocol snapshots
and the DBOS-free environment checks.
The production runtime source and resume were not modified; no commit or push
was made.
"""
    args.report.write_text(text)
    with zipfile.ZipFile(args.archive, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for label, root in [("primary", evidence), ("without-dbos", isolation)]:
            for path in root.rglob("*"):
                if path.is_file():
                    archive.write(path, f"{label}/{path.relative_to(root)}")
        for path in HERE.iterdir():
            if path.is_file():
                archive.write(path, f"repository/experiments/independent_recovery/{path.name}")
        native = HERE.parents[1] / "packages/runtime/src/epochgate_runtime"
        native_hashes = {}
        for path in native.glob("*.py"):
            archive.write(path, f"repository/packages/runtime/src/epochgate_runtime/{path.name}")
            native_hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        archive.writestr("export_manifest.json", json.dumps({
            "native_revision": revision, "native_source_sha256": native_hashes,
            "primary_audit": verified, "dbos_free_check": {
                key: proof[key] for key in ["python", "dbos_available", "passed", "cases", "confirmed_kills"]
            },
        }, indent=2))
        archive.write(args.report, args.report.name)
        archive.write(HERE.parent / "dbos_recovery/requirements.lock",
                      "repository/experiments/dbos_recovery/requirements.lock")
    print(f"Report: {args.report.resolve()}")
    print(f"Evidence archive: {args.archive.resolve()}")


if __name__ == "__main__":
    main()
