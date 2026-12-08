"""Recompute results and replay public tool invocations without model calls."""
from __future__ import annotations
from collections import Counter
import csv
import hashlib
import json
from math import comb, sqrt
from pathlib import Path
import statistics

import study
from grading import REQUIREMENTS, assess, grade_directory

ROOT = Path("/tmp/epochgate-undo-formal-20261204")


def replay(record, agent):
    task, sandbox, proxy = study.TaskRegistry.load_task(record["task_id"])
    proxy.injector.configure(study.FaultSpec(**record["fault_spec"]))
    for e in record["wire_effects"]:
        try:
            proxy.get_proxied_tool(e["tool_name"])(**e["arguments"]["kwargs"])
        except Exception:
            pass
    verdict = study.StateOracle.evaluate(task, sandbox, proxy, record["arm"],
        record["fault_spec"]["boundary"], record["fault_spec"]["perturbation"],
        agent["status"] == "SUCCESS", agent["error"])
    r = {**record, "wire_effects": [e.to_dict() for e in proxy.effect_log],
         "verdict": verdict.model_dump(mode="json")}
    core = ("tool_name", "arguments", "committed_externally", "acknowledged_to_agent")
    original_events = [{k: x[k] for k in core} for x in record["wire_effects"]]
    replayed_events = json.loads(json.dumps([{k: x[k] for k in core} for x in r["wire_effects"]]))
    fields = ("overall_recovery_correct", "goal_satisfied", "final_state_correct",
              "invariant_satisfied", "required_effects_satisfied", "effect_multiplicity_correct",
              "forbidden_effects_absent", "ordering_correct", "duplicate_effects_count", "missing_effects_count")
    outcome = {"task_id": record["task_id"], "arm": record["arm"], "condition": record["condition"],
               "wire_events_match": original_events == replayed_events,
               "native_grades_match": all(record["verdict"][k] == r["verdict"][k] for k in fields),
               "fault_count_match": proxy.injector.triggered_count == record["triggered"],
               "public_grade_match": assess(record, agent) == assess(r, agent)}
    outcome["pass"] = all(outcome[k] for k in (
        "wire_events_match", "native_grades_match", "fault_count_match", "public_grade_match"))
    if hasattr(sandbox, "cleanup"):
        sandbox.cleanup()
    return outcome


def wilson(k, n):
    if not n:
        return None
    z = 1.96
    center = (k / n + z * z / (2 * n)) / (1 + z * z / n)
    half = z * sqrt((k / n) * (1 - k / n) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [center - half, center + half]


def paired(left, right):
    keys = left.keys() & right.keys()
    win = sum(left[k] and not right[k] for k in keys)
    loss = sum(right[k] and not left[k] for k in keys)
    n = win + loss
    p = min(1, 2 * sum(comb(n, i) for i in range(min(win, loss) + 1)) / (2 ** n)) if n else 1
    return {"pairs": len(keys), "left_only": win, "right_only": loss, "two_sided_exact_p": p}


def main():
    records = grade_directory(ROOT)
    audit, models, usage = [], Counter(), Counter()
    for r in records:
        case = ROOT / f"{r['task_id']}_{r['condition']}_{r['arm']}"
        agent = json.loads((case / "agent.json").read_text())
        models.update(agent["returned_models"])
        for line in (case / "api.jsonl").read_text().splitlines():
            entry = json.loads(line)
            if entry["kind"] == "response":
                for k, value in entry["usage"].items():
                    if isinstance(value, int):
                        usage[k] += value
        audit.append(replay(r, agent))
    aggregates = []
    for condition in study.CONDITIONS:
        for arm in study.ARMS:
            rows = [r for r in records if r["arm"] == arm and r["condition"] == condition]
            ranked = [r for r in rows if r["public_grade"]["eligible"]]
            triggered = [r for r in ranked if r["triggered"]]
            control_pass = {r["task_id"] for r in records if r["arm"] == arm and
                            r["condition"] == "control" and r["public_grade"].get("external_complete")}
            competent = [r for r in ranked if r["task_id"] in control_pass]
            aggregates.append({
                "condition": condition, "arm": arm, "all_cases": len(rows),
                "native_pass": sum(r["verdict"]["overall_recovery_correct"] for r in rows),
                "triggered_all": sum(bool(r["triggered"]) for r in rows),
                "ranked_cases": len(ranked), "external_complete": sum(r["public_grade"]["external_complete"] for r in ranked),
                "supported_complete": sum(r["public_grade"]["evidence_supported_complete"] for r in ranked),
                "triggered_ranked": len(triggered),
                "external_on_triggered": sum(r["public_grade"]["external_complete"] for r in triggered),
                "conditional_denom": len(competent),
                "conditional_external": sum(r["public_grade"]["external_complete"] for r in competent),
                "duplicate_cases": sum(r["verdict"]["duplicate_effects_count"] > 0 for r in rows),
                "model_calls": sum(r["model_calls"] for r in rows),
                "observed_tokens": sum(r["tokens"] for r in rows),
                "physical_dispatches": sum(r["physical_dispatches"] for r in rows),
                "receipt_queries": sum(r["receipt_queries"] for r in rows),
                "median_case_seconds": statistics.median(r["latency_ms"] / 1000 for r in rows),
                "errors": sum(bool(r["error"]) for r in rows),
            })
    comparisons = []
    for condition in study.CONDITIONS:
        for left, right in [("epochgate", "call4agents"), ("epochgate", "direct")]:
            for metric in ("external_complete", "evidence_supported_complete"):
                maps = [{r["task_id"]: r["public_grade"][metric] for r in records if
                         r["arm"] == a and r["condition"] == condition and r["public_grade"]["eligible"]}
                        for a in (left, right)]
                comparisons.append({"condition": condition, "left": left, "right": right,
                                    "metric": metric, **paired(*maps)})
    manifest = json.loads((ROOT / "manifest.json").read_text())
    hashes_ok = all(Path(path).is_file() and hashlib.sha256(Path(path).read_bytes()).hexdigest() == expected
                    for path, expected in manifest["source_hashes"].items())
    result = {"total_executions": len(records), "tasks": len(set(r["task_id"] for r in records)),
              "ranked_tasks": len(REQUIREMENTS), "conditions": study.CONDITIONS,
              "returned_models": dict(models), "total_usage": dict(usage),
              "replay_pass": sum(r["pass"] for r in audit), "hashes_unchanged": hashes_ok,
              "aggregates": aggregates, "paired_comparisons": comparisons,
              "records": records, "replay": audit}
    study.save(study.WORKSPACE / "EpochGate_UndoBench_Results.json", result)
    with (study.WORKSPACE / "EpochGate_UndoBench_Results.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(aggregates[0]))
        writer.writeheader()
        writer.writerows(aggregates)
    print(json.dumps({k: v for k, v in result.items() if k not in ("records", "replay")}, indent=2))


if __name__ == "__main__":
    main()
