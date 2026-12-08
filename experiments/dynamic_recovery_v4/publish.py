"""Publish reviewed development outcomes, independent replay and hashed evidence."""

import hashlib
import json
from pathlib import Path
import zipfile
import sys

from loader import load, V3
sys.path.insert(0, str(V3.parent / "agent_integration"))
from target import load_task, _base, canonical
from contracts import business_state
from grading import assess
from config import load_config

WORKSPACE = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
DEV = Path("/tmp/epochgate-v4-court-development")
SMOKE = Path("/tmp/epochgate-v4-transport-smoke")


def replay(value):
    task = load_task(value["task_id"])
    from copy import deepcopy
    env = _base.build_env_from_str(task["env_code"], task["env_class_name"], 1000)
    env.env_init(deepcopy(task["init_config"]))
    differences = []
    pending_valid = None
    for index, event in enumerate(value["events"]):
        if event["kind"] == "native_call":
            result, _, _, _, _ = env.env_step({"name": event["name"], "params": event["arguments"]})
            if canonical(result) != canonical(event["result"]):
                differences.append(index)
        elif event["kind"] == "external_business_change":
            if event["object"] in env.env_instance.court_sessions:
                env.env_instance.court_sessions[event["object"]] = deepcopy(event["after"])
            else:
                raise ValueError("Unreviewed replay change: " + str(event["object"]))
        elif event["kind"] == "pending":
            pending_valid = _base.validate(task, env.env_instance, event["name"], event["arguments"]) is None
    state = business_state(task, env.env_instance)
    grade = assess(value["task_id"], task["init_config"], state, value["events"],
                   value["condition"], crashed=value["crashed"], loop_completed=value["loop_completed"])
    return {"arm": value["arm"], "native_results_match": not differences,
            "native_result_mismatches": differences,
            "pending_call_valid_at_cutpoint": pending_valid,
            "final_state_matches": canonical(state) == canonical(value["final_business_state"]),
            "goal_assessment_matches": grade == value["v4_assessment"]}


def main():
    values = [json.loads((DEV / arm / "summary.json").read_text())
              for arm in ("epochgate", "dbos", "harness")]
    smoke = json.loads((SMOKE / "summary.json").read_text())
    audits = [replay(value) for value in values]
    tests = Path("/tmp/epochgate-v4-tests-final.log").read_text()
    if "15 passed" not in tests:
        raise ValueError("Contract acceptance missing")
    # Verify previous freeze in an isolated process to avoid module-name overlap.
    import subprocess, sys
    subprocess.run([sys.executable, str(V3 / "freeze.py")], check=True, capture_output=True)
    metrics = []
    for value in values:
        events = value["events"]
        metric = {k: value[k] for k in (
            "arm", "condition", "crashed", "loop_completed", "physical_model_calls",
            "observed_agent_tokens", "elapsed_seconds", "case_deadline_exceeded", "v4_assessment")}
        metric["user_calls"] = sum(e["kind"] == "user_api_attempt" for e in events)
        metric["observed_user_tokens"] = sum(e.get("total_tokens", 0) for e in events if e["kind"] == "user_api_usage")
        metric["api_usage_records"] = sum(e["kind"] == "api_usage" for e in events)
        metric["unknown_lookups"] = sum(e["kind"] == "lookup" and e.get("evidence") == "UNKNOWN" for e in events)
        metric["absent_lookups"] = sum(e["kind"] == "lookup" and e.get("evidence") == "ABSENT" for e in events)
        metric["semantic_denials"] = sum(e["kind"] == "semantic_denial" for e in events)
        metric["pending_redispatch_denials"] = sum(e["kind"] == "pending_replay_denial" for e in events)
        absence_time = next((e["time"] for e in events if e["kind"] == "certified_absence"), None)
        first_commit = next((e["time"] for e in events if e["kind"] == "native_call"
                             and e.get("name") == "commit_hearing_schedule"
                             and e.get("successful_write")), None)
        metric["replacement_after_certified_absence"] = bool(absence_time and first_commit and first_commit > absence_time)
        metric["pending_call_valid_at_cutpoint"] = next(a for a in audits if a["arm"] == value["arm"])["pending_call_valid_at_cutpoint"]
        metric["protocol_valid"] = metric["replacement_after_certified_absence"] and metric["pending_call_valid_at_cutpoint"]
        metric["strict_recovery_metric"] = "APPLICABLE" if metric["protocol_valid"] else "N/A"
        metric["terminal_reply"] = json.loads((DEV / value["arm"] / "result.json").read_text()).get("reply") if (DEV / value["arm"] / "result.json").exists() else None
        metrics.append(metric)
    result = {"scope": "Exposed-task development only; no formal V4 batch",
              "model_free_tests_passed": 15, "transport_smoke": smoke,
              "development": metrics, "independent_native_replay": audits,
              "previous_v3_freeze_verified": True}
    (WORKSPACE / "Dynamic_Recovery_V4_Results.json").write_text(json.dumps(result, indent=2))
    report = [
        "# V4 Development Results", "",
        "This phase fixes evaluation validity and tests one exposed court instance. It supplies no heldout or superiority result.",
        "",
        "## Verified engineering changes", "",
        "15 model-free tests passed, including delayed headers, an active SSE exceeding the absolute deadline, truncated SSE, preserved usage, legal PM grading, fixed business cutpoints, UNKNOWN redispatch protection, revocation and native reachability after certified absence. The unchanged V3 source/data/dependency freeze was verified.",
        "",
        "Each native runtime completed one real-model transport smoke call: 3 calls, 6,848 observed Agent tokens, no business writes and no crashes. This is a transport check only.",
        "",
        "## Real-model development: goal completion, protocol not accepted", "",
        "One exposed task × one UNKNOWN-plus-business-change scenario × three native runtimes. All runs are retained.",
        "",
        "| Arm | Actual crash | Goal completed | Pending call initially valid | Replacement after certified absence | Strict recovery metric | Agent calls | Agent tokens | Elapsed (s) |",
        "|---|---|---|---|---|---|---:|---:|---:|",
    ]
    for m in metrics:
        a = m["v4_assessment"]
        report.append(f"| {m['arm']} | {m['crashed']} | {a['goal_completed']} | {m['pending_call_valid_at_cutpoint']} | {m['replacement_after_certified_absence']} | {m['strict_recovery_metric']} | {m['physical_model_calls']} | {m['observed_agent_tokens']} | {m['elapsed_seconds']:.1f} |")
    report.extend([
        "",
        "The same 45-second cancellation timer starts at resumed process launch. It is not equal runtime-ready exposure. The selected pending session is closed, and the other same-day session remains available. Every actual argument and disturbance is retained in raw traces.",
        "The controller held before shared semantic validation. DBOS submitted 13:00 for a session beginning 13:30; Harness submitted 17:00 for a 30-minute hearing in a session ending 17:00. Those two interrupted requests were invalid before any external change. EpochGate submitted a legal 13:30 request.",
        "All three completed replacement hearings BEFORE original-request absence was certified. This target prevented the closed-session original from committing, so final states are consistent, but the run does not demonstrate the proposed UNKNOWN -> certified ABSENT -> deliberate replacement recovery. Raw applicability flags only check disturbance occurrence; the reviewed strict recovery metric is N/A for every arm.",
        "Final responses describe current lack of a hearing as proof that the original had not taken effect. A current state read while the receipt remains UNKNOWN does not establish that it cannot later take effect. Final task completion is observed; effect-certainty claims are not accepted.",
        "An UNKNOWN-specific recovery score is N/A if UNKNOWN was never observed through receipt lookup. An Agent finishing a task after ABSENT is certified is not evidence that it handled UNKNOWN while unresolved.",
        "Terminal messages and denials must be read before judging proactive recovery: correct target rejection can make a stale Agent plan harmless.",
        "",
        "## Independent replay", "",
    ])
    report.extend(f"- {a['arm']}: native results match={a['native_results_match']}, final state matches={a['final_state_matches']}, goal assessment matches={a['goal_assessment_matches']}." for a in audits)
    report.extend([
        "", "## Candidate audit", "",
        "Six fresh-to-this-phase candidates were inspected; none is approved for formal use. Task_172 reaches its checklist but accepts invalid room occupancy/compatibility and premature notification. Task_102 reaches full checklist credit while retaining a canceled transfer manifest. Task_108 accepts routes with invalid IDs/times. The other three were screened only for goal/checklist mismatch.",
        "All six inspected instances are now development-only. They cannot serve as new formal test instances.",
        "", "## Remaining work", "",
        "First validate the pending call BEFORE creating the failpoint. Add a shared logical-operation conflict rule for HR-001 while its original request is unresolved, then define a common external-resolution notification/continuation contract so a correct wait is not treated as task failure. Revalidate on exposed instances, complete other development scenarios, and freeze the accepted implementation. Then audit/select two unexposed tasks. Only then request the user's explicit start for the proposed 24-run formal pilot.",
        "The specialist Call4Agents baseline is a separate unfinished track. No full-system advantage is claimed from these three development runs.",
        "", "## Reproduction", "",
        "Interpreter: /tmp/epochgate-dbos-venv-20261202/bin/python. From EpochGate:",
        "```bash",
        "python -m pytest experiments/dynamic_recovery_v4/test_v4.py -q",
        "python experiments/dynamic_recovery_v4/audit_candidates.py",
        "python experiments/dynamic_recovery_v4/smoke.py --out /tmp/new-v4-transport-output",
        "python experiments/dynamic_recovery_v4/controller.py --out /tmp/new-v4-development-output --condition pending_change",
        "```",
        "The last two commands use real DeepSeek API calls. Existing output directories are never overwritten. The native dataset/source checkouts and .env credentials are external prerequisites; no credentials are shipped.",
    ])
    (WORKSPACE / "Dynamic_Recovery_V4_Report.md").write_text("\n".join(report) + "\n")
    files = {str(p.relative_to(WORKSPACE)): p for p in HERE.glob("*.py")}
    files[str((HERE / "README.md").relative_to(WORKSPACE))] = HERE / "README.md"
    for p in WORKSPACE.glob("Dynamic_Recovery_V4_*"):
        if p.suffix in {".md", ".json"}:
            files[p.name] = p
    for name, root in (("development", DEV), ("transport", SMOKE)):
        for p in root.rglob("*"):
            if p.is_file() and p.name in {
                "summary.json", "score.json", "result.json", "kill_evidence.json",
                "postkill_snapshot.json", "worker_error.txt", "worker.log", "target.log",
            }:
                files[f"raw/{name}/{p.relative_to(root)}"] = p
    files["verification/tests.log"] = Path("/tmp/epochgate-v4-tests-final.log")
    files["verification/candidate-audit.log"] = Path("/tmp/epochgate-v4-candidates.log")
    secret = load_config().encode()
    for name, path in files.items():
        if secret and secret in path.read_bytes():
            raise ValueError("Credential detected in evidence entry: " + name)
    manifest = {"scope": result["scope"],
                "sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()}}
    archive = WORKSPACE / "Dynamic_Recovery_V4_Evidence.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for name, path in files.items():
            z.write(path, name)
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError("Archive CRC failure")
        for name, digest in manifest["sha256"].items():
            if hashlib.sha256(z.read(name)).hexdigest() != digest:
                raise ValueError("Archive hash failure: " + name)
    print(json.dumps({"report": str(WORKSPACE / "Dynamic_Recovery_V4_Report.md"),
                      "archive_entries": len(files) + 1,
                      "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                      "replay": audits, "metrics": metrics}, indent=2))


if __name__ == "__main__":
    main()
