"""Publish complete evidence in AppWorld's official encrypted format."""
import hashlib
import csv
import json
from pathlib import Path
import shutil
import sys
import zipfile

from appworld.common.constants import PASSWORD, SALT
from appworld.common.crypto import pack_bundle, bundle_file_list
from common import HERE, atomic
from config import load_config

WORKSPACE = HERE.parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def report(session, output):
    sessions = [session, session.parent / "followup", session.parent / "continuation",
                session.parent / "final_continuation"]
    rows = [{**row, "batch": source.name} for source in sessions
            for row in json.loads((source / "analysis.json").read_text())]
    pilot = session.parent / "agent_pilot"
    accounting = [json.loads((p / "accounting.json").read_text()) for p in [pilot] + sessions]
    cost = sum(a["cost_bound_cny"] + a.get("pending_bound_cny", 0) for a in accounting)
    requests = sum(a["requests"] for a in accounting)
    assert cost <= 3.00000001
    qualified = sum(r["recovery_qualified"] for r in rows)
    text = [
        "# Native multi-tool recovery qualification",
        "",
        f"Fully qualified recovery executions across retained batches: **{qualified}**. "
        "Qualification requires task completion, real operation depth, dependent "
        "tool effects, both observed repairs, three actual SIGKILLs and independent replay.",
        "The requested complex long-task recovery capability remains unvalidated. "
        "Only one actual kill and one successful resource repair were observed. "
        "The committed-send lost-response cut and deleted-draft adjustment were not "
        "reached. No real-Agent execution completed the native task.",
        "",
        "This study uses a declared prepare/inspect/send workflow on two public native "
        "task instances from one workflow family. Draft preparation and verification are workflow choices, rather than "
        "a claim about the shortest possible benchmark solution. The two interventions "
        "test file relocation and unsent-draft replacement. They preserve the original "
        "decisions and template contents. They do not test changing hiring decisions, "
        "financial constraints or arbitrary workflow-wide business replanning.",
        "",
        "| Batch | Task | Condition | Native full score | Meaningful Agent calls | Tools | "
        "Dependency depth | Observed repairs | Kills | Replay |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in rows:
        score = f"{r.get('passed_tests', 0)}/{r.get('num_tests', '?')}"
        text.append(f"| {r['batch']} | {r['task_id']} | {r['condition']} | {score} | "
                    f"{r['meaningful_agent_calls']} | {r['agent_tool_types']} | "
                    f"{r['observed_dependency_depth']} | {r['observed_adjustments']} | "
                    f"{r['actual_kills']}/{r['planned_kills']} | {r['replay_consistent']} |")
    text += [
        "",
        "Authentication, runtime prerequisite checks, external mutations and repeated "
        "identical reads are excluded from meaningful Agent operation counts. The "
        "reported dependency depth comes from observed file paths and native draft "
        "and attachment IDs. Protected per-call edge evidence is retained.",
        "",
        "An uninterrupted condition with the same external changes separates resource "
        "repair difficulty from interruption loss. Every condition uses the same "
        "recovery checks. These are not competing-system comparisons and cannot "
        "establish superiority over Call4Agents, DBOS or a same-information model baseline.",
        "",
        "## All attempts and cost",
        "",
        "The scripted native preflight used zero model requests, executed 38 native "
        "operations and passed all 14 native checks. It is not an Agent result.",
        "The initial real-Agent pilot prepared all seven drafts but was stopped before "
        "sending by its conservative CNY 0.5 reservation ceiling. It is retained as "
        "incomplete, with native score 2/14. Its full trajectory and native state "
        "were independently replayed consistently.",
        "The first six-run batch failed before the first injected fault. Every run "
        "proposed a non-null reply-draft subject, violating a native cross-field "
        "precondition, and the adapter conservatively retained the rejected request "
        "as unresolved. These six runs are integration failures, not measurements "
        "of post-interruption recovery. All remain in the results.",
        "The followup restored parameter descriptions and added pre-dispatch checks "
        "for the native null-subject rule and the declared separate attachment stage. "
        "It is limited to one matched task instance under changes and recovery within "
        "the original aggregate spending ceiling. It is explicitly a changed revision.",
        "The recovery followup repaired the moved attachment but hit its 150,000-token "
        "ceiling after draft inspection. Its matched changes execution stopped on "
        "the reservation ceiling. Both remain incomplete.",
        "Continuation phases restore the same recovery episode's current native "
        "checkpoint, durable state and queue in separate directories. The native "
        "provider restarts between phases. Completed discovery pages are superseded "
        "by persisted draft bindings; unrelated draft rows and duplicate observations "
        "are omitted from inference only, with the original records retained. "
        "Authority, letters, target drafts and effect evidence remain available. "
        "The per-run ceiling is raised to 250,000 while combined spending stays "
        "within CNY 3. Cumulative kills include the prefix; they are not independent "
        "additional recovery trials or a fresh uninterrupted three-kill execution.",
        "Both continuations stopped on reservation ceilings. The Agent repeated "
        "thread and draft verification instead of dispatching ready replies. Those "
        "reads are excluded from meaningful depth counts. The initial validation "
        "classification error and limits unsuitable for the long workflow are "
        "harness/Agent integration failures, not positive recovery evidence.",
        "",
        f"New real model requests, including that pilot: **{requests}**. "
        f"Conservative total cost bound: **CNY {cost:.6f}**, within the CNY 3 ceiling. "
        "No local model inference was used.",
        "",
        "The two task instances are exposed development cases. No unseen generalization "
        "claim is supported. The native provider survives worker replacement; provider "
        "crash injection, simultaneous writers and remote provider-side fencing are not tested. "
        "Provider restarts between budget-stopped continuation phases are recorded.",
        "Unknown send outcomes are reconciled through public message and attachment "
        "identity. Unestablished effects stop. The adapter's unknown-outcome recovery "
        "is not complete for every exposed write tool; this batch planned lost responses "
        "at email send, and other cuts before dispatch.",
        "",
        "Failures, budget stops and missing exposure remain in the table. Source "
        "digests saved at run startup, the final adapter and revision notes, complete model/tool records, initial/final "
        "checkpoints, kill proofs and replay results are retained in the encrypted "
        "evidence bundle. Prior two-hour shopping runs are not counted here.",
    ]
    for r in rows:
        if not r.get("native_success") or r["actual_kills"] != r["planned_kills"]:
            text += ["", f"- {r['run_id']}: {r.get('stop')}; retained as observed."]
    output.write_text("\n".join(text) + "\n")
    fields = ("batch", "task_id", "condition", "native_success", "meaningful_agent_calls",
              "repeated_identical_agent_reads", "agent_tool_types", "observed_dependency_depth",
              "observed_adjustments", "actual_kills", "planned_kills", "replay_consistent",
              "model_requests", "model_cost_bound_cny", "stop")
    with output.with_suffix(".csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    kills = set()
    for source in sessions:
        for p in source.glob("task*/kill_evidence.jsonl"):
            for line in p.read_text().splitlines():
                item = json.loads(line)
                kills.add((item["pid"], item["time"]))
    atomic(output.with_suffix(".json"), {"rows": rows, "controller_execution_phases": len(rows) + 1,
                                         "model_started_phases": 1 + sum(r["model_requests"] > 0 for r in rows),
                                         "independent_task_instances": 2, "task_episodes": 9,
                                         "unique_actual_kills": len(kills),
                                         "total_requests": requests,
                                         "total_cost_bound_cny": cost, "qualified_recovery_runs": qualified})
    return cost


def export(session, output):
    stage = session.parent / "delivery"
    stage.mkdir(exist_ok=True)
    protected = stage / "protected"
    for name in ("agent_pilot", "qualification", "followup", "continuation", "final_continuation", "native_preflight",
                 "qualification_a97e35d_1", "qualification_a97e35d_2", "qualification_a97e35d_3"):
        source = session.parent / name
        if source.exists():
            shutil.copytree(source, protected / name, dirs_exist_ok=True)
    for p in session.parent.glob("*.log"):
        (protected / "logs").mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, protected / "logs" / p.name)
    native_root = Path("/tmp/epochgate-appworld-pilot-20261204/experiments/outputs")
    for source in (session, session.parent / "agent_pilot", session.parent / "followup",
                   session.parent / "continuation", session.parent / "final_continuation"):
        for path in source.glob("task*/result.json"):
            r = json.loads(path.read_text())
            for suffix in ("", "_independent_replay"):
                actual = native_root / (r["experiment"] + suffix) / "tasks" / r["task_id"]
                if actual.exists():
                    shutil.copytree(actual, protected / "native" / source.name
                                    / (r["run_id"] + suffix), dirs_exist_ok=True)
    key = load_config().encode()
    for p in protected.rglob("*"):
        if p.is_file():
            assert key not in p.read_bytes(), "API credential detected"
    bundle = stage / "appworld_evidence.bundle"
    members = pack_bundle(str(bundle), str(stage), ["protected"], PASSWORD, SALT)
    assert set(members) == set(bundle_file_list(str(bundle), PASSWORD, SALT))
    for p in (output, output.with_suffix(".json"), output.with_suffix(".csv"),
              WORKSPACE / "EpochGate_Complex_Recovery_Protocol_20261207.md"):
        shutil.copy2(p, stage / p.name)
    repo = HERE.parents[1]
    for folder in (HERE, HERE.parent / "obligation_pilot",
                   repo / "packages/runtime/src/epochgate_runtime"):
        if not folder.exists():
            continue
        for p in folder.glob("*.py"):
            dest = stage / "source/EpochGate" / p.relative_to(repo)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
    config = HERE.parent / "agent_integration/config.py"
    dest = stage / "source/EpochGate/experiments/agent_integration/config.py"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(config, dest)
    (stage / "README.md").write_text(
        "Read the report and protocol before interpreting this development qualification.\n"
        "Task-specific inputs, tools, model conversations, native data and score traces "
        "are in appworld_evidence.bundle. Use AppWorld's official unpack_bundle with its "
        "official PASSWORD/SALT constants; do not redistribute plaintext protected data.\n"
        "Source dependencies retain the original repository directories. Map the copied "
        "case.json native_root to your installed AppWorld data directory. Replay using "
        "EpochGate/experiments/complex_recovery/analyze.py --replay <copied-run-directory>; replay invokes no model.\n"
        "The model pilot's failure is retained. Qualification source digests were saved "
        "before execution. The source tree contains the final adapter and later "
        "analysis/export support. Exact earlier adapter file snapshots are not "
        "claimed; full prompts and native trajectories are retained for replay.\n")
    files = [p for p in stage.rglob("*") if p.is_file()
             and "protected" not in p.relative_to(stage).parts and p.name != "SHA256SUMS.json"]
    for p in files:
        assert key not in p.read_bytes()
    manifest = {str(p.relative_to(stage)): sha(p) for p in files}
    atomic(stage / "SHA256SUMS.json", manifest)
    archive = WORKSPACE / "EpochGate_Complex_Recovery_Artifact_20261207.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files + [stage / "SHA256SUMS.json"]:
            z.write(p, str(p.relative_to(stage)))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert all(hashlib.sha256(z.read(name)).hexdigest() == value for name, value in manifest.items())
    atomic(WORKSPACE / "EpochGate_Complex_Recovery_Delivery_20261207.json",
           {"archive": archive.name, "bytes": archive.stat().st_size, "sha256": sha(archive),
            "encrypted_files": len(members), "credential_scan_passed": True,
            "hashes_verified": True})
    print(json.dumps({"archive": str(archive), "encrypted_files": len(members)}))


if __name__ == "__main__":
    session = Path(sys.argv[1]).resolve()
    output = Path(sys.argv[2]).resolve()
    report(session, output)
    export(session, output)
