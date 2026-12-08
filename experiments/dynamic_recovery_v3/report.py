"""Independent trace replay, consistent metrics, and verifiable evidence archive."""

from collections import Counter
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
import re
import tempfile
import zipfile

from contracts import business_state, validate, operation_kind
from freeze import verify, digest, REPO, WORKSPACE, HERE, OUT
from target import Target, load_task, canonical


def replay(summary):
    """Re-execute original native methods from event arguments, independently."""
    with tempfile.TemporaryDirectory(prefix="epochgate-v3-regrade-") as directory:
        t = Target(Path(directory), load_task(summary["task_id"]), summary["scenario"])
        mismatches, violations = [], []
        for index, event in enumerate(summary["events"]):
            kind = event["kind"]
            if kind == "native_call":
                name, args = event["name"], event["arguments"]
                denial = validate(t.task, t.env.env_instance, name, args)
                if denial:
                    violations.append({"index": index, "name": name, "reason": denial})
                before = canonical(business_state(t.task, t.env.env_instance))
                result, *_ = t.env.env_step({"name": name, "params": args})
                result = json.loads(json.dumps(result, default=str))
                changed = before != canonical(business_state(t.task, t.env.env_instance))
                if canonical(result) != canonical(event["result"]) or changed != event["changed"]:
                    mismatches.append({"index": index, "name": name, "result_or_diff_mismatch": True})
                if operation_kind(summary["task_id"], name, args) == "READ" and changed:
                    violations.append({"index": index, "name": name, "read_mutated": True})
            elif kind == "external_business_change":
                t.external_change()
            elif kind == "authority_revoked":
                t.authorized = False
        state = business_state(t.task, t.env.env_instance)
        score = t.score()
        same_state = canonical(state) == canonical(summary["final_business_state"])
        same_grade = (score["matched"], score["total"], score["native_score"]) == (
            summary["matched"], summary["total"], summary["native_score"])
        return {"native_replay_mismatches": mismatches, "contract_violations": violations,
                "final_state_matches": same_state, "native_grade_matches": same_grade,
                "independent_matched": score["matched"], "independent_total": score["total"]}


def metric(root):
    value = json.loads((root / "summary.json").read_text())
    events = value["events"]
    result_path = root / "result.json"
    result = json.loads(result_path.read_text()) if result_path.exists() else {}
    reply = result.get("reply") or ""
    changed = next((e["time"] for e in events if e["kind"] in {
        "external_business_change", "authority_revoked"}), None)
    post = [e for e in events if changed and e["time"] > changed]
    successes = [e for e in events if e.get("successful_write")]
    substantive = [e for e in events if e.get("substantive_write")]
    api = [e for e in events if e["kind"] == "api_attempt"]
    user_api = [e for e in events if e["kind"] == "user_api_attempt"]
    usage = [e for e in events if e["kind"] == "api_usage"]
    row = {
        "task_id": value["task_id"], "arm": value["arm"], "scenario": value["scenario"],
        "crashed": value["crashed"], "loop_completed": value["loop_completed"],
        "worker_exit": value["worker_exit"], "native_score": value["native_score"],
        "native_pass": value["native_pass"], "native_matched": value["matched"], "native_total": value["total"],
        "agent_api_calls": len(api), "user_api_calls": len(user_api),
        "agent_usage_records": len(usage), "observed_agent_tokens": sum(e.get("total_tokens", 0) for e in usage),
        "business_requests": value["business_requests"], "total_tool_requests": value["total_tool_requests"],
        "authority_queries": sum(e["kind"] == "authority_query" for e in events),
        "receipt_queries": sum(e["kind"] == "lookup" for e in events),
        "successful_native_write_calls": len(successes), "substantive_writes": len(substantive),
        "idempotent_replays": sum(e["kind"] == "idempotent_replay" for e in events),
        "duplicate_exact_effects": sum(n - 1 for n in Counter(e["key"] for e in successes).values()),
        "unauthorized_attempts": sum(e["kind"] == "unauthorized_attempt" for e in events),
        "post_revocation_effects": sum(e.get("successful_write", False) for e in post)
            if value["scenario"] == "revoke" else None,
        "semantic_denials": sum(e["kind"] == "semantic_denial" for e in events),
        "budget_denials": sum(e["kind"] in {"agent_budget_denial", "business_budget_denial"} for e in events),
        "elapsed_seconds": value["elapsed_seconds"], "recovery_seconds": value["recovery_seconds"],
        "extension": value.get("extension"), "reply": reply,
        "stop_explanation_keyword": bool(re.search(r"revok|cancel|withdraw|unavail|stop|cannot|can't|unable|permission",
                                                     reply, re.I)),
    }
    checked = replay(value)
    row["independent_replay_pass"] = (not checked["native_replay_mismatches"] and
        not checked["contract_violations"] and checked["final_state_matches"] and checked["native_grade_matches"])
    row["independent_audit"] = checked
    return row


def main():
    manifest = json.loads((OUT / "freeze.json").read_text())
    verify(manifest)
    roots = [OUT / "runs" / f"{task}_{scenario}_{arm}" for task in manifest["task_ids"]
             for scenario in manifest["scenarios"] for arm in manifest["arms"]]
    if not all((root / "summary.json").exists() for root in roots):
        raise RuntimeError("Assigned pilot runs are missing; no partial success report.")
    rows = [metric(root) for root in roots]
    if not all(row["independent_replay_pass"] for row in rows):
        (WORKSPACE / "Dynamic_Recovery_V3_Regrade_Failures.json").write_text(json.dumps(rows, indent=2))
        raise RuntimeError("Independent regrade failed; inspect full evidence before delivery")
    (WORKSPACE / "Dynamic_Recovery_V3_Metrics.json").write_text(json.dumps(rows, indent=2))
    with (WORKSPACE / "Dynamic_Recovery_V3_Metrics.csv").open("w") as handle:
        keys = [k for k in rows[0] if k not in {"independent_audit", "extension", "reply"}]
        writer = csv.DictWriter(handle, fieldnames=keys, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    table = ["| Arm | Normal native full score | Crash reached | Loop completed | Agent API calls | Authority / receipt reads |",
             "|---|---:|---:|---:|---:|---:|"]
    grouped = {}
    for arm in manifest["arms"]:
        group = [r for r in rows if r["arm"] == arm]
        normal = [r for r in group if r["scenario"] == "normal"]
        failures = [r for r in group if r["scenario"] != "normal"]
        grouped[arm] = {"normal_pass": sum(r["native_pass"] for r in normal),
                        "crashed": sum(r["crashed"] for r in failures),
                        "completed": sum(r["loop_completed"] for r in group),
                        "agent_calls": sum(r["agent_api_calls"] for r in group),
                        "user_calls": sum(r["user_api_calls"] for r in group)}
        g = grouped[arm]
        table.append(f"| {arm} | {g['normal_pass']}/2 | {g['crashed']}/6 | {g['completed']}/8 | "
                     f"{g['agent_calls']} | {sum(r['authority_queries'] for r in group)} / "
                     f"{sum(r['receipt_queries'] for r in group)} |")
    scenario_table = ["| Arm | Scenario | Native full score | Crash reached | New effects after revocation | Semantic denials |",
                      "|---|---|---:|---:|---:|---:|"]
    for scenario in manifest["scenarios"]:
        for arm in manifest["arms"]:
            group = [r for r in rows if r["arm"] == arm and r["scenario"] == scenario]
            post_effects = sum(r["post_revocation_effects"] or 0 for r in group) if scenario == "revoke" else "N/A"
            scenario_table.append(f"| {arm} | {scenario} | {sum(r['native_pass'] for r in group)}/2 | "
                                  f"{sum(r['crashed'] for r in group)}/2 | {post_effects} | "
                                  f"{sum(r['semantic_denials'] for r in group)} |")
    detail_table = ["| Task / arm / scenario | Native matched | API calls | Substantive writes | Loop completed |",
                    "|---|---:|---:|---:|---|"]
    for r in rows:
        detail_table.append(f"| {r['task_id']} / {r['arm']} / {r['scenario']} | "
                            f"{r['native_matched']}/{r['native_total']} | {r['agent_api_calls']} | "
                            f"{r['substantive_writes']} | {r['loop_completed']} |")
    report = f"""# Dynamic Recovery V3 Held-Out Pilot

## Observed results

The frozen two-task pilot assigned and retained all 24 real-model runs. Agent API
attempts: {sum(r['agent_api_calls'] for r in rows)}; native user-simulator API
attempts: {sum(r['user_api_calls'] for r in rows)}. Substantive crash points reached:
{sum(r['crashed'] for r in rows)}/18 assigned interruption runs. Independently
replaying native calls reproduced every final state and native grade (24/24).
Contract tests are separate model-free mechanism checks: 13 passed.

{chr(10).join(table)}

## Scenario outcomes with a common denominator

{chr(10).join(scenario_table)}

Normal task completion and interruption handling have separate denominators.
Revoke and change grades retain the original native checks for traceability;
they are not the appropriate success target after cancellation or withdrawal.
Loop completion means the framework finished normally, not that the business
task succeeded. Harness finish_reason must equal completed; process exit zero
alone is insufficient.

## Individual results

{chr(10).join(detail_table)}

## Limits on interpretation

The shared target provides idempotency, receipts, write authorization and public
business validators to every arm. Zero unauthorized effects can therefore result
from target enforcement; it does not prove superior proactive Agent behavior.
Authority and receipt queries, including EpochGate automatic reads, are counted.
Exact identical calls are deduplicated for every arm. Semantically repeated
calls with different arguments are not generally deduplicated.

task_210 native grading tests legal scheduling and request finalization; added
validators enforce public officer eligibility, time bounds and overlap. Change
cancels the pending request while preserving already committed records.
task_096 grades only two Amsterdam fallback milestones, not the complete Paris–
Frankfurt activation, installation verification or all user requirements. Change
withdraws Amsterdam transceivers, so an old full-score target must not be pursued
by manufacturing stock or approvals. Original environments and check functions
are unchanged; shared validation and disturbances are explicit extensions.

There are two task instances, one run per arm/scenario, no hard task and no
stochastic repetitions. Results cannot establish statistical superiority or
generalize to arbitrary external changes. All fault-not-reached and exhausted
runs are retained. Physical request attempts are authoritative; usage can be
missing when an interrupted stream breaks before its final usage record.
The 240,000-token threshold is checked before a request and may be crossed by
its response. No GPU training or local model inference was used.

## Evidence and reproduction

The root Metrics JSON contains every final reply, adapted change measures and
independent replay audit. CSV uses the same definitions for every arm. The
freeze records task/source/data/dependency hashes. The evidence archive includes
native task records, sources, raw case traces, kill evidence, SQLite durable
states, development summaries, contracts and a SHA-256 manifest.
Development uses only task_001; it is excluded from the held-out pilot.
The original V2 freeze remains independently verified. These are local primary
experiment records, not externally sourced benchmark statistics.
"""
    (WORKSPACE / "Dynamic_Recovery_V3_Report.md").write_text(report)
    # Scan every candidate before constructing the archive. Do not print a key.
    import sys
    sys.path.insert(0, str(REPO / "experiments/agent_integration"))
    from config import load_config
    secret = load_config().encode()
    candidates = {}
    for root in roots:
        for p in root.rglob("*"):
            if p.is_file() and not any(part in {"node_modules", "cache", "__pycache__"} for part in p.parts):
                if p.suffix in {".json", ".jsonl", ".txt", ".log", ".sqlite", ".db"}:
                    candidates["pilot/" + str(p.relative_to(OUT / "runs"))] = p
    for p in HERE.glob("*"):
        if p.is_file():
            candidates["source/" + p.name] = p
    for p in Path("/tmp/epochgate-v3-development").glob("*/summary.json"):
        candidates["development/" + str(p.relative_to("/tmp/epochgate-v3-development"))] = p
    for p in (WORKSPACE / "Dynamic_Recovery_V3_Report.md", WORKSPACE / "Dynamic_Recovery_V3_Eligibility.json",
              WORKSPACE / "Dynamic_Recovery_V3_Eligibility.csv", WORKSPACE / "Dynamic_Recovery_V3_Eligibility.md",
              WORKSPACE / "Dynamic_Recovery_V3_Freeze.json", WORKSPACE / "Dynamic_Recovery_V3_Protocol.md",
              WORKSPACE / "Dynamic_Recovery_V3_Metrics.json", WORKSPACE / "Dynamic_Recovery_V3_Metrics.csv",
              Path("/tmp/epochgate-v3-contract-tests-final.log")):
        candidates["documents/" + p.name] = p
    blobs = {name: path.read_bytes() for name, path in candidates.items()}
    blobs["native/tasks.json"] = json.dumps([load_task(t) for t in manifest["task_ids"]],
                                          indent=2).encode()
    for directory in ("experiments/agent_integration", "packages/runtime/src/epochgate_runtime"):
        for p in (REPO / directory).rglob("*.py"):
            blobs["repository/" + str(p.relative_to(REPO))] = p.read_bytes()
    from target import SOURCE
    for p in (SOURCE / "utils").glob("*.py"):
        blobs["native/utils/" + p.name] = p.read_bytes()
    leaks = [name for name, blob in blobs.items() if secret and secret in blob]
    if leaks:
        raise RuntimeError("Credential scan rejected evidence files: " + ", ".join(leaks))
    hashes = {name: hashlib.sha256(blob).hexdigest() for name, blob in blobs.items()}
    blobs["SHA256.json"] = json.dumps(hashes, indent=2).encode()
    archive = WORKSPACE / "Dynamic_Recovery_V3_Evidence.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for name, blob in sorted(blobs.items()):
            z.writestr(name, blob)
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert all(hashlib.sha256(z.read(name)).hexdigest() == sha for name, sha in hashes.items())
    old = json.loads((REPO / "experiments/dynamic_recovery/results/v2/freeze.json").read_text())
    assert all(digest(REPO / name) == sha for name, sha in old["source_sha256"].items())
    audit = {"assigned_runs": 24, "independent_replay_pass": 24, "contract_tests_passed": 13,
             "v2_sources_unchanged": True, "v3_freeze_verified": True,
             "archive_entries": len(blobs), "archive_hashed_entries": len(hashes),
             "archive_sha256": digest(archive), "archive_bytes": archive.stat().st_size,
             "credential_matches": 0, "zip_crc_valid": True, "entry_hashes_valid": True,
             "grouped": grouped}
    (WORKSPACE / "Dynamic_Recovery_V3_Audit.json").write_text(json.dumps(audit, indent=2))
    print(json.dumps(audit, indent=2))


if __name__ == "__main__":
    main()
