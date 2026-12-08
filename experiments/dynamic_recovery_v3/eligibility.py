"""Initialization audit and task dispositions, without model calls."""

from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
from copy import deepcopy

from audit_tasks import inspect, USED
from target import DATA, SOURCE, build_env_from_str, evaluate_check_functions

WORKSPACE = Path(__file__).resolve().parents[3]


def main():
    rows = [json.loads(line) for line in DATA.read_text().splitlines()]
    audits = []
    for row in rows:
        audit = inspect(row)
        try:
            env = build_env_from_str(row["env_code"], row["env_class_name"], 1000)
            env.env_init(deepcopy(row["init_config"]))
            score, matched, total, details = evaluate_check_functions(row["check_functions"], env.get_state_info())
            audit.update({"initial_score": score, "initial_matched": matched, "initial_total": total,
                          "initial_check_details": details, "initialization_valid": True})
        except Exception as exc:
            audit.update({"initialization_valid": False,
                          "initialization_error": f"{type(exc).__name__}: {exc}"})
            audit["static_screen"] = False
        audits.append(audit)
    summary = {
        "records": len(rows), "basic_static_pass": sum(a["static_screen"] for a in audits),
        "initialization_valid": sum(a["initialization_valid"] for a in audits),
        "always_false_check_tasks": [a["task_id"] for a in audits if a["always_false_checks"]],
        "development_only": sorted(USED),
        "selected_tasks": ["task_210", "task_096"],
        "dataset_sha256": hashlib.sha256(DATA.read_bytes()).hexdigest(),
        "audit": audits,
        "limitations": [
            "No model calls in this audit. Initial check execution is not a solvability proof.",
            "AST potential-read labels miss local aliases and must not classify runtime effects.",
            "Only selected tasks have manually reviewed operation contracts and API witnesses.",
            "The two selected native tasks are a small convenience-constrained pilot, not representative sampling.",
            "task_096 native checks cover fallback milestones only, not completed bilateral activation.",
        ],
    }
    (WORKSPACE / "Dynamic_Recovery_V3_Eligibility.json").write_text(json.dumps(summary, indent=2))
    with (WORKSPACE / "Dynamic_Recovery_V3_Eligibility.csv").open("w") as handle:
        fields = ("task_id", "difficulty", "declared_solvable", "development_only",
                  "static_screen", "initialization_valid", "initial_matched", "initial_total",
                  "always_false_checks")
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for audit in audits:
            writer.writerow(audit)
    text = f"""# Dynamic Recovery V3 Eligibility Audit

## Scope and observed results

All {len(rows)} native records were inspected without an Agent model call.
{summary['initialization_valid']} environments initialized and their original
checks executed. {summary['basic_static_pass']} records passed the basic static
screen. This screen is not a general proof of solvability. Trivially always-false
checks were found in: {', '.join(summary['always_false_check_tasks']) or 'none'}.
The full per-task evidence is in the accompanying JSON/CSV.

## Selected pilot tasks

| Native task | Reason for bounded inclusion | Native grading limit |
|---|---|---|
| task_210, easy | First hash-ranked easy candidate; legal scheduling plus status transition; native API witness satisfies all seven checks | Exact officer/session checks; separate public eligibility, time, overlap and cancellation validation added |
| task_096, medium | First hash-ranked medium candidate; multiple handoff/protocol actions; native API witness satisfies both checks | Only two fallback milestones; cannot establish full activation or real hardware installation |

The 24-run pilot has two tasks, four scenarios and three arms. No hard task is
included. Selection is frozen before any new-task model run; no outcome-based
replacement is allowed.

## Reviewed exclusions and unresolved candidates

| Task | Evidence | Disposition |
|---|---|---|
| task_021, first hard candidate | Conflict blocks TC_1_2; catalog lacks a conveyor-clearance setter; six checks cover manual welding while the request requires the full shipping path | Excluded from full-objective pilot; no success-based hard replacement |
| task_072 | Alert checker returns False on every path; also procedure type Knee Replacement differs from room specialty strings Orthopedics | Ineligible native full-score evaluation |
| task_047 | Checks demand open bridge, expired permit and deferred repair, rather than completed repair and material/crew confirmation | Excluded from task-completion comparisons |
| task_033 | Native assignment checks permit/equipment but omits access closure validation; update_work_order_status clears crew assignment even for In Progress | Reviewed but not included in this bounded pilot |
| task_020, task_108, task_172, task_099, task_067, task_102 | In initial hash shortlist; no complete manual operation/grading audit | Not claimed eligible or invalid; no model runs |

IDs {', '.join(sorted(USED))} were model-used previously and remain development-only.

## Method and provenance

The source dataset is the local STT-Arena JSONL, SHA-256
`{summary['dataset_sha256']}`. The source checkout is `{SOURCE}`. Original generated
environments, initialization and checks are preserved. Exact code is packaged
with the pilot evidence; local primary evidence takes precedence over prose.
Potential write/read lists in the static JSON describe direct AST detections,
not reviewed operation contracts: dictionary aliases can hide mutations.
The runtime uses an explicit reviewed per-task contract instead of this heuristic.

Reachability witnesses use native tools with evaluator-known parameters. They
are mechanism evidence, not model performance, and are not passed to the Agent.
Every arm gets the same shared business validators and public tool information.
Native scores and adapted safety/behavior measures are reported separately.
"""
    (WORKSPACE / "Dynamic_Recovery_V3_Eligibility.md").write_text(text)
    print(json.dumps({k: v for k, v in summary.items() if k != "audit"}, indent=2))


if __name__ == "__main__":
    main()
