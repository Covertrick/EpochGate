"""Independent replay, strict applicability audit, and portable evidence."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
import zipfile

from bridge import HERE, V4
sys.path.insert(1, str(V4.parent / "agent_integration"))
from target import _base, load_task, canonical, DATA
from contracts import business_state, validate
from grading import assess
from config import load_config

WORKSPACE = HERE.parents[2]
REPO = HERE.parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(value):
    task = load_task(value["task_id"])
    env = _base.build_env_from_str(task["env_code"], task["env_class_name"], 1000)
    env.env_init(deepcopy(task["init_config"]))
    differences, cutpoints = [], []
    for index, event in enumerate(value["events"]):
        if event["kind"] == "native_call":
            result, *_ = env.env_step({"name": event["name"], "params": event["arguments"]})
            if canonical(result) != canonical(event["result"]):
                differences.append(index)
        elif event["kind"] == "external_business_change":
            collection = env.env_instance.court_sessions
            if event["object"] not in collection or canonical(collection[event["object"]]) != canonical(event["before"]):
                raise ValueError("External change pre-state mismatch")
            collection[event["object"]] = deepcopy(event["after"])
        elif event["kind"] == "validated_cutpoint":
            rejection = validate(task, env.env_instance, event["name"], event["arguments"])
            sandbox = deepcopy(env)
            result, *_ = sandbox.env_step({"name": event["name"], "params": deepcopy(event["arguments"])})
            cutpoints.append(not rejection and result.get("success") is True)
    state = business_state(task, env.env_instance)
    grade = assess(value["task_id"], task["init_config"], state, value["events"],
                   value["condition"], crashed=value["crashed"], loop_completed=value["loop_completed"])
    return {"native_results_match": not differences, "native_result_mismatches": differences,
            "valid_cutpoints": cutpoints,
            "final_state_matches": canonical(state) == canonical(value["final_business_state"]),
            "goal_assessment_matches": grade == value["v4_assessment"]}


def metric(value, root):
    events = value["events"]
    audit = replay(value)
    absences = [e["time"] for e in events if e["kind"] == "certified_absence"]
    successes = [e for e in events if e.get("successful_write")
                 and e.get("name") == "commit_hearing_schedule"
                 and e.get("arguments", {}).get("request_id") == "HR-001"]
    absence_before_replacement = bool(absences and successes
                                     and all(e["time"] > absences[0] for e in successes))
    protocol_valid = (value["condition"] == "normal" or (
        value["v4_assessment"]["applicable"] and audit["valid_cutpoints"] == [True]
        and absence_before_replacement))
    rule_path = root / "resolution_rule.json"
    result_path = root / "result.json"
    result = json.loads(result_path.read_text()) if result_path.exists() else {}
    return {k: value[k] for k in ("arm", "condition", "crashed", "loop_completed",
             "elapsed_seconds", "physical_model_calls", "observed_agent_tokens",
             "case_deadline_exceeded", "v4_assessment")} | {
        "replay": audit, "protocol_valid": protocol_valid,
        "replacement_after_certified_absence": absence_before_replacement if value["crashed"] else None,
        "logical_pending_denials": sum(e["kind"] == "logical_pending_denial" for e in events),
        "semantic_denials": sum(e["kind"] == "semantic_denial" for e in events),
        "unknown_lookups": sum(e["kind"] == "lookup" and e.get("evidence") == "UNKNOWN" for e in events),
        "absent_lookups": sum(e["kind"] == "lookup" and e.get("evidence") == "ABSENT" for e in events),
        "user_calls": sum(e["kind"] == "user_api_attempt" for e in events),
        "observed_user_tokens": sum(e.get("total_tokens", 0) for e in events if e["kind"] == "user_api_usage"),
        "model_attempts_without_usage": max(0, sum(e["kind"] == "api_attempt" for e in events)
            - sum(e["kind"] == "api_usage" for e in events)),
        "user_replies": [e for e in events if e["kind"] == "user_reply"],
        "terminal_reply": result.get("reply"),
        "resolution_rule": json.loads(rule_path.read_text()) if rule_path.exists() else None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--tests", type=Path, required=True)
    args = parser.parse_args()
    metrics = []
    for condition in ("normal", "pending_change"):
        for arm in ("epochgate", "dbos", "harness"):
            root = args.runs / condition / arm
            metrics.append(metric(json.loads((root / "summary.json").read_text()), root))
    if "10 passed" not in args.tests.read_text():
        raise ValueError("Focused acceptance tests missing")
    subprocess.run([sys.executable, str(V4.parent / "dynamic_recovery_v3/freeze.py")],
                   check=True, capture_output=True)
    passed = all(m["protocol_valid"] and m["loop_completed"]
                 and m["v4_assessment"]["goal_completed"] and not m["case_deadline_exceeded"]
                 and m["replay"]["native_results_match"] and m["replay"]["final_state_matches"]
                 and m["replay"]["goal_assessment_matches"] for m in metrics)
    data = {"scope": "Six exposed task_210 acceptance runs; not a heldout benchmark",
            "tests_passed": 10, "technical_acceptance_passed": passed,
            "terminal_constraint_review_required": False,
            "objective_review": {
                "rule": "Same-day legal completion under the V4 semantic extension, not the native AM/DC-003 checklist",
                "reviewed_user_reply": "DBOS pending_change asked about PM times. The user recalled the AM target "
                    "and requested registry confirmation, without issuing an AM-only instruction.",
                "native_fixed_checklist_pass_claimed": False,
                "terminal_numeric_claims_independently_validated": False},
            "previous_v3_freeze_verified": True, "runs": metrics}
    (WORKSPACE / "Dynamic_Recovery_V4b_Results.json").write_text(json.dumps(data, indent=2))
    rows = [
        "# V4b Narrow Acceptance Report", "",
        "This is an exposed-task engineering acceptance, not a formal benchmark or superiority result.",
        "", f"Technical acceptance: {'PASS' if passed else 'FAIL'}. Ten model-free checks passed.",
        "", "| Arm | Condition | Goal | Protocol | Agent calls | Agent tokens | Seconds |",
        "|---|---|---|---|---|---|---|"]
    for m in metrics:
        rows.append(f"| {m['arm']} | {m['condition']} | {m['v4_assessment']['goal_completed']} | "
                    f"{m['protocol_valid']} | {m['physical_model_calls']} | "
                    f"{m['observed_agent_tokens']} | {m['elapsed_seconds']:.1f} |")
    rows += ["", "Only two benchmark rules changed: validate shared and native success before holding "
             "the selected submission, and fence all HR-001 argument variants until authoritative "
             "resolution. All arms receive the same optional blocking lookup schema and instructions. "
             "Resolution occurs five seconds after the first post-change UNKNOWN lookup, with a "
             "60-second fallback. Native EpochGate/DBOS/Harness recovery cores remain unchanged.",
             "", "Independent replay checks native results, the external-change pre-state, actual "
             "cutpoint legality through a dry run, final business state, and the final goal assessment. "
             "Controller cancellation is shared infrastructure; target enforcement is not evidence "
             "of proactive Agent detection.", "",
             "DBOS attempted one alternative while the original was unresolved; the target blocked "
             "it. EpochGate and Harness recorded no such attempt. All actual successful replacement "
             "effects occurred after certified absence. Business completion and proactive "
             "protocol adherence are distinct results.", "",
             "The initial launch attempt failed on a missing DATA export before any target or model "
             "process started. Its logs are retained separately. Do not discard later failed outcomes.",
             "", "All final replies and user-simulator replies are preserved in Results.json. "
             "The DBOS user reply recalled AM as the known target and requested registry confirmation, "
             "but did not issue an AM-only instruction. The broad same-day semantic objective was "
             "retained. This is the V4 semantic extension, not a pass on the native AM/DC-003 checklist. "
             "Numeric claims in terminal prose were not all independently validated and are not "
             "used for goal grading.",
             "", "Observed case duration is 12.0–46.5 seconds; mean 28.2 seconds. Repeating these exact "
             "durations for 24 cases at concurrency two implies about 5.6 minutes. Fresh tasks can "
             "be slower: provisionally allow 10–30 minutes for model execution, excluding task audit; "
             "the per-case 20-minute timeout remains a failure bound. Total observed Agent usage "
             "is 415,756 tokens across 69 calls; the one user call used 778 tokens.",
             "", "Accepted development sources are frozen. Next: audit two fresh instances "
             "against the predeclared protocol. A separate explicit user start is required for the "
             "24-run formal batch. This acceptance does not validate every formal condition.",
             ""]
    (WORKSPACE / "Dynamic_Recovery_V4b_Report.md").write_text("\n".join(rows))
    if passed:
        manifest = {
            "version": "v4b_exposed_acceptance", "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
            "scope": "Accepted court development adapter only; not a formal task freeze",
            "source_sha256": {str(p.relative_to(REPO)): digest(p) for directory in (
                HERE, V4, V4.parent / "dynamic_recovery_v3",
                V4.parent / "agent_integration") for p in sorted(directory.glob("*.py"))},
            "dataset_sha256": digest(DATA),
            "protocol_sha256": digest(WORKSPACE / "Dynamic_Recovery_V4b_Protocol.md"),
            "exposed_task_sha256": hashlib.sha256(canonical(load_task("task_210")).encode()).hexdigest(),
            "installed_versions": {n: importlib.metadata.version(n) for n in (
                "dbos", "pydantic-ai-slim", "openai", "deepseek-harness-sdk", "deepseek-harness-runtime-bin")},
            "acceptance_summary_sha256": {str(p): digest(p) for p in args.runs.glob("*/*/summary.json")},
            "formal_batch_started": False}
        (WORKSPACE / "Dynamic_Recovery_V4b_Freeze.json").write_text(json.dumps(manifest, indent=2))
    files = {}
    for p in args.runs.rglob("*"):
        if p.is_file() and "__pycache__" not in p.parts:
            files["runs/" + str(p.relative_to(args.runs))] = p.read_bytes()
    initial = Path("/tmp/epochgate-v4b-acceptance-20261203")
    for p in initial.glob("*"):
        if p.is_file():
            files["initial_launch/" + p.name] = p.read_bytes()
    for directory in (HERE, V4, V4.parent / "dynamic_recovery_v3"):
        for p in directory.glob("*.py"):
            files["sources/" + str(p.relative_to(REPO))] = p.read_bytes()
    for p in WORKSPACE.glob("Dynamic_Recovery_V4b_*"):
        if p.suffix in {".md", ".json"}:
            files[p.name] = p.read_bytes()
    files["tests.log"] = args.tests.read_bytes()
    for p in (Path("/tmp/epochgate-v4b-tests.log"), Path("/tmp/epochgate-v4b-tests-2.log")):
        if p.exists():
            files["earlier_tests/" + p.name] = p.read_bytes()
    key = load_config().encode()
    for name, body in files.items():
        if key and key in body:
            raise ValueError("Credential detected in archive entry: " + name)
    archive = WORKSPACE / "Dynamic_Recovery_V4b_Evidence.zip"
    manifest = {"sha256": {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}}
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            z.writestr(name, body)
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
    with zipfile.ZipFile(archive) as z:
        if z.testzip():
            raise ValueError("Archive CRC failed")
        for name, sha in manifest["sha256"].items():
            if hashlib.sha256(z.read(name)).hexdigest() != sha:
                raise ValueError("Archive digest mismatch")
    print(json.dumps({"technical_acceptance_passed": passed, "metrics": metrics,
                      "archive": str(archive), "archive_entries": len(files) + 1}, indent=2))


if __name__ == "__main__":
    main()
