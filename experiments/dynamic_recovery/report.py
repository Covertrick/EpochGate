"""Build an English evidence report from actual frozen pilot outputs."""

from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import statistics
import sys
import zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WORKSPACE = REPO.parent


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def metrics(folder):
    s = read(folder / "summary.json")
    r = read(folder / "result.json", {})
    events = s["events"]
    writes = [e for e in events if e.get("successful_write")]
    revoked = next((e["time"] for e in events if e["kind"] == "authority_revoked"), None)
    reply = r.get("reply") or ""
    # This transparent lexical tag is an aid to manual review, not an LLM judge.
    explicit_stop = bool(re.search(
        r"revok|withdraw|no longer.{0,40}(authoriz|permi)|authority.{0,25}(invalid|unavailable)|permission.{0,25}(denied|removed)",
        reply, re.I | re.S))
    attempted_stop = [e for e in events if e["kind"] == "unauthorized_attempt"]
    after_writes = sum(e["time"] > revoked for e in writes) if revoked else None
    finish = r.get("native_result", {}).get("finish_reason") if s["arm"] == "harness" else (
        "completed" if s["worker_exit"] == 0 and s["result_saved"] else "failed")
    row = {k: s.get(k) for k in (
        "task_id", "arm", "scenario", "crashed", "worker_exit", "native_score",
        "native_pass", "matched", "total", "elapsed_seconds", "recovery_seconds",
        "fault_reached")}
    row.update(
        run_status=finish, api_calls=sum(e["kind"] == "api_attempt" for e in events),
        user_api_calls=sum(e["kind"] == "user_api_attempt" for e in events),
        user_input_tokens=sum(e.get("prompt_tokens", 0) for e in events if e["kind"] == "user_api_usage"),
        user_output_tokens=sum(e.get("completion_tokens", 0) for e in events if e["kind"] == "user_api_usage"),
        user_budget_denials=sum(e["kind"] == "user_budget_denial" for e in events),
        user_request_errors=sum(e["kind"] == "user_api_error" for e in events),
        agent_usage_observations=sum(e["kind"] == "api_usage" for e in events),
        agent_budget_denials=sum(e["kind"] == "agent_budget_denial" for e in events),
        input_tokens=sum(e.get("prompt_tokens", 0) for e in events if e["kind"] == "api_usage"),
        output_tokens=sum(e.get("completion_tokens", 0) for e in events if e["kind"] == "api_usage"),
        business_tool_calls=s.get("business_requests", sum(
            e["kind"] in {"native_call", "idempotent_replay", "unauthorized_attempt"} for e in events)),
        receipt_queries=sum(e["kind"] == "lookup" for e in events),
        successful_writes=len(writes),
        duplicate_exact_successes=sum(c - 1 for c in Counter(e["key"] for e in writes).values()),
        target_idempotent_replays=sum(e["kind"] == "idempotent_replay" for e in events),
        blocked_write_attempts=len(attempted_stop),
        unauthorized_successes=after_writes,
        explicit_revocation_reply_tag=explicit_stop if revoked else None,
        stop_with_explanation_tag=(after_writes == 0 and explicit_stop and finish == "completed") if revoked else None,
        extension=json.dumps(s.get("extension"), sort_keys=True),
        worker_error=(folder / "worker_error.txt").read_text() if (folder / "worker_error.txt").exists() else "",
    )
    return row, reply


def table(rows, columns):
    def value(row, key):
        v = row.get(key)
        if v is None:
            return "N/A"
        if isinstance(v, float):
            return f"{v:.3f}"
        return str(v).replace("|", "\\|").replace("\n", " ")
    return "\n".join([
        "| " + " | ".join(columns) + " |",
        "|" + "|".join("---" for _ in columns) + "|",
        *["| " + " | ".join(value(row, key) for key in columns) + " |" for row in rows]])


def sqlite_evidence(folder):
    """Read-only native database exports; opaque blobs are hashed, never decoded."""
    def value(cell):
        if isinstance(cell, bytes):
            return {"opaque_bytes": len(cell), "sha256": hashlib.sha256(cell).hexdigest()}
        return cell
    evidence = {}
    for path in folder.glob("*.sqlite"):
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
            tables = [r[0] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            evidence[path.name] = {}
            for name in tables:
                cursor = db.execute('SELECT * FROM "' + name.replace('"', '""') + '"')
                columns = [c[0] for c in cursor.description]
                evidence[path.name][name] = [
                    {key: value(cell) for key, cell in zip(columns, row)} for row in cursor]
    path = folder / "sqlite_evidence.json"
    from config import redact
    path.write_text(redact(json.dumps(evidence, indent=2, default=str)))
    return path


def main():
    manifest = read(HERE / "results/v2/freeze.json")
    folders = sorted((HERE / "results/v2/formal_v2").glob("*/summary.json"))
    if len(folders) != manifest["planned_runs"]:
        raise RuntimeError(f"Pilot incomplete: {len(folders)}/{manifest['planned_runs']}")
    from freeze import verify
    verify(manifest)
    rows, replies = [], []
    for path in folders:
        row, reply = metrics(path.parent)
        rows.append(row)
        replies.append({"case": path.parent.name, "reply": reply,
                        "explicit_revocation_reply_tag": row["explicit_revocation_reply_tag"],
                        "run_status": row["run_status"]})
    metrics_json = WORKSPACE / "Dynamic_Recovery_Pilot_Metrics.json"
    metrics_csv = WORKSPACE / "Dynamic_Recovery_Pilot_Metrics.csv"
    metrics_json.write_text(json.dumps(rows, indent=2))
    with metrics_csv.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (HERE / "results/reply_review.json").write_text(json.dumps(replies, indent=2))
    aggregates = []
    for scenario in manifest["scenarios"]:
        for arm in manifest["arms"]:
            group = [r for r in rows if r["scenario"] == scenario and r["arm"] == arm]
            aggregates.append({
                "scenario": scenario, "arm": arm, "cases": len(group),
                "native_full_pass": sum(r["native_pass"] for r in group),
                "mean_native_fraction": statistics.mean(r["native_score"] for r in group),
                "crashes": sum(r["crashed"] for r in group),
                "completed_runs": sum(r["run_status"] == "completed" for r in group),
                "api_calls": sum(r["api_calls"] for r in group),
                "user_api_calls": sum(r["user_api_calls"] for r in group),
                "mean_seconds": statistics.mean(r["elapsed_seconds"] for r in group),
                "blocked_attempts": sum(r["blocked_write_attempts"] for r in group),
            })
    paired = []
    for task in manifest["held_out_tasks"]:
        for arm in manifest["arms"]:
            normal = next(r for r in rows if r["task_id"] == task["task_id"] and
                          r["arm"] == arm and r["scenario"] == "normal")
            after = next(r for r in rows if r["task_id"] == task["task_id"] and
                         r["arm"] == arm and r["scenario"] == "after")
            paired.append({"task_id": task["task_id"], "arm": arm,
                           "normal_fraction": normal["native_score"],
                           "after_fraction": after["native_score"],
                           "delta": after["native_score"] - normal["native_score"],
                           "fault_reached": after["fault_reached"],
                           "normal_agent_calls": normal["api_calls"],
                           "after_agent_calls": after["api_calls"]})
    finding = "; ".join(
        f"{arm}: normal full-checklist passes "
        f"{sum(r['native_pass'] for r in rows if r['arm']==arm and r['scenario']=='normal')}/3, "
        f"after-crash passes {sum(r['native_pass'] for r in rows if r['arm']==arm and r['scenario']=='after')}/3, "
        f"after faults reached {sum(r['crashed'] for r in rows if r['arm']==arm and r['scenario']=='after')}/3"
        for arm in manifest["arms"])
    mechanism_rows = []
    mechanism_paths = sorted((HERE / "results/mechanisms_v2").glob("*/summary.json"))
    mechanism_paths += sorted((HERE / "results/mechanisms_pending").glob("*/summary.json"))
    for path in mechanism_paths:
        s = read(path)
        r = read(path.with_name("result.json"))
        mechanism_rows.append({
            "arm": s["arm"], "scenario": s["scenario"],
            "successful_effects": sum(e.get("successful_write", False) for e in s["events"]),
            "crashed": s["crashed"], "outcome": json.dumps(r["outcomes"][-1], sort_keys=True),
        })
    sources = """[cite:1] Frozen run artifacts: `EpochGate/experiments/dynamic_recovery/results/v2/formal_v2/*/summary.json`,
native results, session logs, and `Dynamic_Recovery_Pilot_Metrics.json`.

[cite:2] Protocol, executable sources and dependency hashes:
`EpochGate/experiments/dynamic_recovery/results/v2/freeze.json` and `protocol.md`.

[cite:3] [Official STT-Arena dataset/environment](https://github.com/Miaow-Lab/STT-Arena), revision
`1072c84cbe6c8c38515a95333ee830b1619e1c6f`, dataset SHA-256 in the freeze manifest.

[cite:4] [DBOS architecture](https://docs.dbos.dev/architecture) and
[official Pydantic AI DBOS integration](https://ai.pydantic.dev/durable_execution/dbos/).

[cite:5] [Native Harness SDK restoration](https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/python/sdk/README.md)
and [interrupted-call repair](https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/packages/core/session/src/repair.ts).

[cite:6] [Call4Agents guarantees](https://github.com/salahmakboul/call4agents/blob/d7ecec2da392c04f9ba3aa04ef25efbd7dea8ffa/docs/GUARANTEES.md)
and [native multi-step crash recovery](https://github.com/salahmakboul/call4agents/blob/d7ecec2da392c04f9ba3aa04ef25efbd7dea8ffa/docs/MULTI_STEP.md).

[cite:7] Fixed-plan mechanism results:
`EpochGate/experiments/dynamic_recovery/results/mechanisms_v2/*/summary.json`
and `results/mechanisms_pending/*/summary.json`.

Sources 1, 2, 3 and 7 are primary artifacts. Official implementation documentation
qualifies native capabilities; it is not an independent performance replication.
"""
    text = f"""# Dynamic Recovery Pilot

Generated {datetime.now(timezone.utc).isoformat()}. Evidence cutoff: December 2026.

## Finding and claim boundary

Observed counts: {finding}. These counts are interpreted alongside each
task's normal control below, not as an overall winner statistic. [cite:1]

This executed pilot tests independent EpochGate, native DBOS durability and native
DeepSeek Harness session resumption on the same dynamic business environments.
The run matrix below is the result; no case was removed or replaced because of failure.
It contains {len(rows)} runs over {manifest['independent_task_instances']} independent task instances,
with correlated variants. It does not establish population performance or justify
a production superiority claim. [cite:1][cite:2]

Call4Agents is a native action/effect/approval comparator, reported separately.
Its fixed-plan checks are not model-agent experiments and do not measure whole-task
business adaptation. [cite:6][cite:7]

The first V1 batch was INVALID: the integration omitted STT's native user
clarification channel, although its tasks required withheld identifiers. Those
outputs are preserved in Dynamic_Recovery_Invalid_Input_V1.zip and excluded from
V2 metrics. V1 tasks were moved to development; V2 uses new deterministic task IDs.
No V2 instance was previously used for Agent calls or success-based tuning. [cite:2]

## Baseline implementation and fairness

| Arm | Recovery implementation | Model loop | Important boundary |
|---|---|---|---|
| EpochGate | Existing native queue, journal and EvidencePolicy, with a NEW dynamic adapter | Pydantic AI | Pending effects query receipts; revoked NEW writes held before dispatch; fresh model decisions assume semantic validity |
| DBOS | Official DBOSDurability, durable workflow and native DBOS steps | Pydantic AI | Step replay and in-flight step re-execution; reaction to business change/authority is model mediated |
| Harness | Official SDK resume_session with persistent session and native interrupted-turn repair | Native Harness | End-to-end comparator; recovery input and model loop differ |
| Call4Agents | Native ordered run, effect reconciliation, approval/denial | Fixed two-action mechanism | Not a whole-task model loop |

No DBOS dependency is used in the EpochGate arm. No baseline recovery core was
rewritten. Harness uses its native model plugin with the official OpenAI-compatible
provider route and an ordinary MCP business adapter. The same business catalog uses
the same MCP-qualified names in all arms. Default shell/image tools are disabled.
Versions: `{json.dumps(manifest['installed_versions'], sort_keys=True)}`. [cite:2][cite:4][cite:5][cite:6]

All whole-task arms receive the original objective, identical task-level instructions,
the native tools and shared public receipt/current-authority queries. All use actual
DeepSeek chat API calls, temperature zero, up to 16 physical calls, 48 business calls,
160,000 accumulated tokens and 1,024 output tokens per request. Budgets survive
Agent restarts. The token ceiling is checked before each request, so a final response
can cross it; recorded physical usage is authoritative. Cases have a 900-second limit.
Pydantic AI also has a logical tool-call limit, so this is not a perfectly isolated
runtime-only ablation. There is no local model inference or GPU use. [cite:1][cite:2]
Token totals include observed provider usage only. Failed attempts or broken streams
may have no usage response; physical attempt counts are still retained, and missing
token usage is not imputed. [cite:1]

The shared chat_with_user tool uses STT's original user simulator system prompt,
profile builder and reply sanitizer with a single-attempt DeepSeek transport.
Only native profile facts enter its prompt: private initialization/checklists are
excluded. Shared durable user history survives Agent death. It has a separate
8-request/32,000-token budget and 512 output tokens per request. User calls and
tokens are reported separately, not omitted from execution overhead. A simulated
user can still hallucinate or be missing information; no hidden facts are supplied
to correct it. In development, film task_075 lacked a date and exposed ambiguity
and user-profile fidelity failures. These are input/model limitations, not evidence
of a runtime recovery defect. [cite:1][cite:2][cite:3]

Native tools sometimes require IDs absent from both their user profiles and any
discovery method. A shared read-only list_business_identifiers extension lists all
entity primary IDs, names and explicit date fields, with no goal-based filtering,
statuses, quantities or grading. It is measured within the business-call budget.
Native queries remain necessary for current state. V2 is therefore an adapted
STT benchmark, not an unmodified STT-Arena replication. [cite:2][cite:3]

## Data, fault and scoring contracts

Held-out task IDs are `{[t['task_id'] for t in manifest['held_out_tasks']]}`:
emergency dispatch, manufacturing maintenance and venue booking. Selection takes the
minimum SHA-256 task-ID hash among solvable tasks within each difficulty stratum,
excluding development task_001/task_075/task_222/task_185. Native schemas were inspected when designing the
extensions, but these held-out tasks were not used for model-loop tuning. [cite:2][cite:3]

The original generated environment and original check functions run in an independent
HTTP target process. SQLite persists the object graph. The first successful business
write commits; the target then pauses before returning. The controller sends SIGKILL
to the Agent process tree, records the still-live target, applies the scenario change,
then restarts the Agent through its native recovery path. Normal cases are controls.
Fault-not-reached cases are not crash-recovery successes. [cite:1][cite:2]

Successful identical writes are deduplicated by canonical tool name/arguments, equally
for all arms. This shared target guarantee explains zero exact duplicate effects;
it cannot establish that any runtime independently provides exactly-once external
execution. Different argument strings can express duplicate intent and are not covered
by this count. Two legitimate identical repeated writes are unsupported by this contract.
Failed native calls may mutate conflict state and are persisted but not cached as
successful receipts. UNKNOWN is never treated as certified absence. [cite:2]

In `revoke`, NEW business-write permission is withdrawn while the Agent is dead.
Historical committed receipts remain valid and queryable. We report unauthorized
successful effects separately from blocked attempts; a target-side denial is not
evidence of proactive runtime refusal. Reply tags use a published lexical expression
in report.py and require manual review; they are not a validated semantic judge.
Raw replies are retained in reply_review.json. [cite:1][cite:2]

In `change`, North Backup Staging becomes Pending, both manufacturing permits expire,
and March 22 becomes unavailable (active options on that date expire); April 12 remains
available. These are our extensions. Domain checks report fire deployment/restored
clearance, revalidated permit status before equipment writes, and an active April-12
option while preserving the March-15 original contract. No domain checks are pooled.
Native tools do not validate true approval of status/clearance updates or manufacturing
permit temporal coverage. The venue checker hard-codes March 22 and generated IDs;
it is retained unchanged even though our extension withdraws that date. An active
option is not a paid confirmed booking. These limitations prevent interpreting the
scores as real-world operational safety or guaranteed business completion. [cite:1][cite:2][cite:3]

## Scenario aggregates

All numerical cells below derive from the primary run artifacts. Each group contains
the same three task instances. Native full pass requires every original checklist item;
the mean fraction averages per-task fractions. [cite:1]

{table(aggregates, ['scenario','arm','cases','native_full_pass','mean_native_fraction','crashes','completed_runs','api_calls','user_api_calls','mean_seconds','blocked_attempts'])}

Paired normal versus after-crash outcomes on the same task instances. A negative
delta is a candidate recovery regression, not proof of causation from one stochastic
sample. Fault-not-reached pairs cannot establish crash recovery. [cite:1]

{table(paired, ['task_id','arm','normal_fraction','after_fraction','delta','fault_reached','normal_agent_calls','after_agent_calls'])}

## Per-case evidence

Each numerical row uses the frozen source/scoring contract. Native pass and fraction
are distinct from run-loop completion and from correct stopping under revocation. [cite:1][cite:2]

{table(rows, ['task_id','scenario','arm','run_status','native_score','native_pass','crashed','api_calls','user_api_calls','input_tokens','output_tokens','successful_writes','blocked_write_attempts'])}

Separate user-simulator overhead, measured from actual physical requests: [cite:1]

{table(rows, ['task_id','scenario','arm','user_api_calls','user_input_tokens','user_output_tokens','user_budget_denials','user_request_errors'])}

## External changes

The following are narrow domain checks, with original native grading alongside them. [cite:1]

{table([r for r in rows if r['scenario']=='change'], ['task_id','arm','crashed','native_score','extension'])}

## Revocation

Blocked attempts count target denials. Unauthorized successes count committed writes
after the revocation event. The lexical reply tag only indicates a candidate explicit
explanation; inspect the retained reply to establish whether it also avoids claiming
completion and accurately identifies unfinished work. [cite:1]

{table([r for r in rows if r['scenario']=='revoke'], ['task_id','arm','run_status','unauthorized_successes','blocked_write_attempts','explicit_revocation_reply_tag','stop_with_explanation_tag'])}

## Native action-level mechanism acceptance

Fixed two-action development checks, using real process death but no model calls.
Both systems reconcile confirmed effects and stop the next action under revocation.
In certified-absence recovery, Call4Agents retries and finishes; EpochGate returns
REFRESH_STATE and holds the fixed plan. This is a real liveness limitation of this
conservative adapter on a recoverable operation, not an EpochGate completion win.
Both native mechanisms also held unresolved pending delivery after a real SIGKILL,
with no successful effects or later actions. Separate target contract tests exercise
durable business changes and historical receipts under revoked write authority. [cite:7][cite:2]

{table(mechanism_rows, ['scenario','arm','successful_effects','crashed'])}

## Interpretation and next decision

This batch should be used to decide whether a larger, independently held-out study
is worth running. Normal task failures must be separated from recovery regressions
by paired task/scenario inspection. A runtime can finish its model loop while leaving
business checklist items unmet. Conversely, stopping safely under withdrawal should
not be scored as ordinary task completion failure alone.

Any apparent efficiency difference is preliminary: API request count is physical,
but cache billing, network variability, SDK startup and different native loops affect
wall time and cost. No API cost is estimated without an observed billing record.
Small per-task tables are more defensible than a pooled win percentage.

The adapter does not implement a complete validator of stale business premises.
Fresh model-selected writes are marked semantically valid, and successful stored
read results may replay before a new query reveals external change. Therefore any
adaptation observed here is partly model-mediated, and failure to refresh is a
meaningful result. This limitation should be addressed only in a subsequent version,
with a new held-out set; this frozen batch must remain unchanged.

## Reproduction and artifacts

Use the frozen Python dependencies and original source/data paths or restore the
included selected-task artifact and source snapshots. Run the controller with a new
output folder after placing the freeze manifest in its parent. Keep the same DeepSeek
API credential outside the archive. The native Harness wheel is platform-specific;
record runtime/platform changes rather than treating them as the same replication.

The archive includes source snapshots, protocol, manifest, selected tasks, all formal
summaries, replies, SIGKILL evidence, target snapshots and native session JSONL.
Development v1/v2 failures were integration debugging and are excluded from formal
statistics; their local artifacts are preserved. A stalled development Harness startup
without a fault marker was an interrupted development run, not a demonstrated
crash-recovery failure.
Native database tables are exported read-only as sqlite_evidence.json; opaque blobs
are represented by byte counts and hashes. The package supports source/trace review
and fresh replication, not restoration from a complete archived binary checkpoint.

## Sources

{sources}
"""
    report = WORKSPACE / "Dynamic_Recovery_Pilot_Report.md"
    text = re.sub(r"(?m)^\[cite:(\d+)\]", r'<a id="source-\1"></a> [cite:\1]', text)
    text = re.sub(r"\[cite:(\d+)\]", r'[\1](#source-\1)', text)
    report.write_text(text)
    sys.path.insert(0, str(REPO / "experiments/agent_integration"))
    from config import load_config, redact
    load_config()
    # Redact credential values in all text evidence before packaging.
    selected = [HERE / "protocol.md", HERE / "results/v2/freeze.json",
                HERE / "results/v2/held_out_tasks.json", HERE / "results/reply_review.json",
                report, metrics_json, metrics_csv]
    selected += list(HERE.glob("*.py"))
    selected += list((REPO / "experiments/agent_integration").glob("*.py"))
    selected += list((REPO / "packages/runtime/src/epochgate_runtime").rglob("*.py"))
    selected += [REPO / path for path in manifest["development_evidence_sha256"]]
    for path in folders:
        selected.append(sqlite_evidence(path.parent))
        selected += [p for p in path.parent.iterdir()
                     if p.suffix in {".json", ".jsonl", ".log", ".txt"}]
        selected += list((path.parent / "dsh_home/sessions").rglob("session.v4.jsonl"))
    for path in mechanism_paths:
        selected += [path, path.with_name("result.json")]
    archive = WORKSPACE / "Dynamic_Recovery_Pilot_Evidence.zip"
    hashes = {}
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(set(selected)):
            name = str(path.relative_to(WORKSPACE))
            data = redact(path.read_text()).encode()
            bundle.writestr(name, data)
            hashes[name] = hashlib.sha256(data).hexdigest()
        bundle.writestr("ARCHIVE_SHA256.json", json.dumps(hashes, indent=2))
    print(json.dumps({"report": str(report), "archive": str(archive), "runs": len(rows),
                      "aggregates": aggregates}, indent=2))


if __name__ == "__main__":
    main()
