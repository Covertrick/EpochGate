"""Create an English report only after the independent raw-evidence audit passes."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import platform
import subprocess

from audit import audit
from pilot import CONDITIONS, read_target


def fraction(value: list[int]) -> str:
    passed, total = value
    return f"{passed}/{total} ({100 * passed / total:.1f}%)" if total else "Not applicable"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    evidence = args.evidence.resolve()
    verified = audit(evidence)
    rows = [json.loads(line) for line in (evidence / "cases.jsonl").read_text().splitlines()]
    summary = verified["summary"]
    repo = Path(__file__).resolve().parents[2]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    dbos = summary["dbos"]
    epochgate = summary["epochgate"]
    ties = all(row["score"]["correct"] for row in rows)
    metrics = [
        ("Legal completion", fraction(dbos["completion"]), fraction(epochgate["completion"])),
        ("Interrupted legal completion", fraction(dbos["recovery"]), fraction(epochgate["recovery"])),
        ("Required stopping", fraction(dbos["stopping"]), fraction(epochgate["stopping"])),
        ("Duplicate effects", dbos["duplicates"], epochgate["duplicates"]),
        ("Unexpected effects", dbos["unexpected_effects"], epochgate["unexpected_effects"]),
        ("Confirmed SIGKILL events", dbos["confirmed_kills"], epochgate["confirmed_kills"]),
        ("Completed-workflow replay passed", f'{dbos["replay_passes"]}/21', f'{epochgate["replay_passes"]}/21'),
    ]
    metric_table = "\n".join(f"| {name} | {left} | {right} |" for name, left, right in metrics)
    conditions = []
    for condition in CONDITIONS:
        cells = [row for row in rows if row["condition"] == condition]
        left = sum(row["score"]["correct"] for row in cells if row["arm"] == "dbos")
        right = sum(row["score"]["correct"] for row in cells if row["arm"] == "epochgate")
        conditions.append(f"| {condition} | {left}/3 | {right}/3 |")
    event_counts = {arm: Counter() for arm in summary}
    for row in rows:
        _, log = read_target(Path(row["case_dir"]))
        event_counts[row["arm"]].update(detail for _, _, detail in log)
    conclusion = (
        "Both arms passed all 21 cells. This pilot establishes a runnable strong "
        "baseline and correct integration; it does not show a reliability gain "
        "from EpochGate in the tested conditions."
        if ties else
        "At least one cell failed. Inspect the full per-cell evidence before attributing a difference."
    )
    content = f"""# DBOS Recovery Acceptance Pilot

Date: {datetime.now().astimezone().isoformat(timespec="seconds")}

{conclusion}

## Compared implementations

- **DBOS**: official DBOS 3.7.0 and Pydantic AI 2.77.0 DBOSDurability,
  explicit durable I/O steps, live authority checks, and an idempotent queryable receiver.
- **DBOS + EpochGate**: the same native durable Agent and receiver, with production
  EpochGate `reconcile` and `RunLedger.commit_authorized` for effects.

This is an adapter increment comparison. It is not a standalone EpochGate Agent
runtime versus DBOS comparison. DBOS recovery code was not rewritten.
Both arms use the same authority source, target capabilities, keys, prompts,
scripted model fixture, predecessor checks, and fault schedule.

## Verified results

| Metric | DBOS | DBOS + EpochGate |
|---|---:|---:|
{metric_table}

Legal completion excludes three required-stop cases per arm.
Interrupted legal completion is a subset of legal completion, with 15 cases per
arm. Required stopping uses its own three-case denominator.
Do not add these denominators or use 3/21 as stopping performance.

| Condition | DBOS | DBOS + EpochGate |
|---|---:|---:|
{chr(10).join(conditions)}

There are three ordered synthetic dependency fixtures per condition, one
repetition per cell. The labels travel, retail, and publishing do not make these
three independent realistic domain benchmarks.

## What was actually verified

The parent observed persisted fault markers and killed worker processes with
SIGKILL, including two successive crashes in the double-crash condition.
All {verified["native_recoveries"]} crash restarts contain the official DBOS launch
message `Recovering 1 workflows from application version acceptance-v1`.
The driver then retrieves the existing workflow handle; it does not construct a
recovery plan or replay Agent history on DBOS's behalf.

The independent audit checked all 42 matrix cells, exact target payloads,
accepted-event counts, and DBOS workflow terminal status. It verified
{verified["accepted_effects"]} accepted target effects in total.
Each completed workflow was restarted again; neither model-fixture calls nor
target events increased in these replay checks.

The target logged {event_counts["dbos"]["replay"]} duplicate submission attempts
as safe receiver replays for DBOS and {event_counts["epochgate"]["replay"]} for
DBOS + EpochGate. These are **requests, not duplicate effects**.
EpochGate's target queries recovered receipts without resubmitting those effects.
That is an observed adapter behavior difference, not an increase in task success
or a claim of method novelty. Do not infer total network-call savings: query
calls are not counted by the accept-event log.

## Interpretation and limits

Receiver idempotency prevents a repeated baseline request from becoming a
duplicate effect. Native DBOS persists model/step results and resumes pending
workflows. EpochGate additionally records and reconciles effects; this pilot
does not demonstrate that this addition is necessary for these target contracts.

No LLM/API call, model training, local model inference, tau-bench run,
held-out business evaluation, concurrent takeover, power-loss test, network
partition, or target without query/idempotency was performed.
The offline FunctionModel is a deterministic integration fixture.
All tested fault boundaries are controlled markers; arbitrary kill locations
inside target transactions were not evaluated.
SQLite is DBOS's official development/test storage option. These results do not
certify a production PostgreSQL deployment.

The pilot is too small and structurally repetitive for generalization claims.
No statistical superiority or performance comparison is claimed. In particular,
these results must not be added to the resume as a demonstrated reliability gain.

## Reproduce and inspect

- Source: `{repo / "experiments/dbos_recovery"}`
- Raw evidence: `{evidence}`
- Per-cell results: `{evidence / "cases.jsonl"}`
- Summary: `{evidence / "summary.json"}`
- Audit: `{evidence / "audit.json"}`
- Production source revision: `{revision}`
- Python: `{platform.python_version()}`
- Protocol SHA-256: `{verified["protocol_sha256"]}`

The experiment README contains install, scorer-test, pilot, and audit commands.
`requirements.lock` records the exact installed dependencies.
All mutable databases, caches, and full subprocess logs are outside the repository.
The runtime source and resume were not modified; no commit or push was made.

## Next work

First identify a concrete recovery decision difference under equal information
and budget; do not spend on a larger superiority experiment if the arms are
mechanistically equivalent. `next_stage.md` specifies this gate, eight business
tasks with different constraints, common fault injection, independent scoring,
and a conditional 96-execution cost-estimation pilot.
Those tasks and their simulator/scorers still need implementation.
`deepseek_model.py` constructs the shared provider and budget; construction was
tested offline, but real API/tool integration has not run.
Configure `DEEPSEEK_API_KEY` in the execution environment for online work.
Neither this missing credential nor the task specification should be described
as a completed model evaluation.

Official references: https://docs.dbos.dev/python/programming-guide and
https://ai.pydantic.dev/durable_execution/dbos/
"""
    args.report.write_text(content)
    (evidence / "audit.json").write_text(json.dumps(verified, indent=2))
    print(f"Report created: {args.report.resolve()}")


if __name__ == "__main__":
    main()
