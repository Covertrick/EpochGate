"""Independent native replay and evidence accounting; no model calls."""
import argparse
import collections
import copy
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from live import ADD, Native, fingerprint
from analyze_feedback import audit_trace
from recovery_state import atomic


def load(path):
    return json.loads(Path(path).read_text())


def lines(path):
    return [json.loads(s) for s in Path(path).read_text().splitlines()] if Path(path).exists() else []


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def replay(root):
    case = load(root / "case.protected.json")
    os.chdir(case["native_root"])
    from appworld import AppWorld
    from appworld.evaluator import evaluate_task
    experiment = root.parent.name + "_" + case["run_id"] + "_independent_replay"
    world = AppWorld(case["episode"]["task_id"], experiment_name=experiment, load_ground_truth=False)
    world.models.close()
    world._load_state(case["checkpoint"])
    native = Native(world)
    matched, mismatches = 0, []
    log = load(root / "native_api_log.protected.json")
    try:
        for i, row in enumerate(log):
            if row["kind"] == "setup":
                continue
            args = {k: v for k, v in row.get("arguments", {}).items() if "token" not in k}
            try:
                answer = native.call(row["tool"], args, row["kind"])
                if "error" in row or answer != row["result"]:
                    mismatches.append({"index": i, "tool": row["tool"], "reason": "result mismatch"})
                else:
                    matched += 1
            except Exception as exc:
                if row.get("error") != type(exc).__name__:
                    mismatches.append({"index": i, "tool": row["tool"], "reason": type(exc).__name__})
                else:
                    matched += 1
        world.save()
        score = evaluate_task(case["episode"]["task_id"], experiment_name=experiment).to_dict()
        original = load(root / "native_score.protected.json")
        same_score = score == original
        atomic(root / "replay_score.protected.json", score)
        atomic(root / "replay_verification.json", {
            "api_results_matched": matched, "mismatches": mismatches,
            "exact_score_match": same_score, "native_success": score["success"],
            "passed": not mismatches and same_score, "experiment": experiment})
        print(json.dumps(load(root / "replay_verification.json")), flush=True)
    finally:
        world.close()


def additive_audit(log, plan):
    """Independent residual arithmetic on public cart reads, outside Gate.check."""
    stage, current, observed, excess = 0, None, 0, []
    for event in log:
        tool = event.get("tool")
        if "error" in event:
            continue
        if tool == "amazon.show_cart":
            current = {str(r["product_id"]): {"quantity": r["quantity"],
                       "gift_wrap_quantity": r["gift_wrap_quantity"]}
                       for r in event["result"]["cart_items"]}
            if stage < len(plan["stages"]) and plan["stages"][stage]["kind"] == "restore":
                if current == plan["stages"][stage]["items"]:
                    stage += 1
        if event["kind"] != "agent_effect":
            continue
        if tool == ADD:
            args = event["arguments"]
            target = (plan["stages"][stage]["items"].get(str(args["product_id"]))
                      if stage < len(plan["stages"]) else None)
            needed = (target["quantity"] - current.get(str(args["product_id"]), {}).get("quantity", 0)
                      if target else 0)
            observed += 1
            if not 0 < args["quantity"] <= needed:
                excess.append({"ordinal": observed, "quantity": args["quantity"], "remaining": needed})
        elif tool == "amazon.place_order":
            stage += 1
    return {"additions": observed, "excess_additions": excess}


def wait_duration(root, finish):
    """Union of real blocked intervals; restart does not multiply waiting time."""
    intervals = []
    for event in lines(root / "waits.jsonl"):
        if event["kind"] == "start":
            intervals.append((event["time"], min(finish, event["due"])))
    merged = []
    for start, end in sorted(intervals):
        if end < start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return sum(b-a for a, b in merged)


def expiry_proof(root, row, case, starts):
    """Verify that a paused worker expired and its successor kept the same wait."""
    pauses = lines(root / "lease_pause.jsonl")
    takeovers = lines(root / "takeovers.jsonl")
    waits = lines(root / "waits.jsonl")
    required = bool(case.get("pause_for_expiry"))
    verified = False
    if required and len(pauses) == 2 and len(takeovers) == 1:
        stop, resume = pauses
        event = takeovers[0]
        old_pid, new_pid = event["old_pid"], event["new_pid"]
        attempt = load(root / f"worker_result_{old_pid}.json")
        old = next((s for s in starts if s["pid"] == old_pid), None)
        new = next((s for s in starts if s["pid"] == new_pid), None)
        rest = [w for w in waits if w["label"] == "dependent_stage"]
        due = case["release_times"][1]
        verified = bool(
            stop["kind"] == "sigstop" and resume["kind"] == "sigcont"
            and stop["pid"] == resume["pid"] == old_pid
            and resume["seconds"] >= case["lease_ttl"]
            and stop["time"] <= event["expired_deadline"] <= resume["time"]
            and attempt["stop"] == "lease_lost"
            and attempt["finished_at"] == event["observed_exit_at"]
            and event["provider_pid"] == row["provider_pid"]
            and old and new and old["epoch"] == attempt["epoch"] == event["owner_epoch"]
            and attempt["owner"] == old["worker"] and new["epoch"] == old["epoch"] + 1
            and old["stage_index"] == new["stage_index"] == 1
            and rest and all(w["due"] == due for w in rest)
            and any(w["kind"] == "released" and w["pid"] == new_pid and w["time"] >= due for w in rest))
    return {"required": required, "verified": verified, "recorded_takeovers": takeovers,
            "pause_events": pauses}


def analyze(session, output):
    paths = sorted(session.glob("*/result.json"))
    events = lines(session / "model/api_events.jsonl")
    followup = (session / "protocol.json").exists() and load(session / "protocol.json").get("mode") == "followup"
    runs = []
    for path in paths:
        root = path.parent
        row = load(path)
        case = load(root / "case.protected.json")
        check = {}
        if (root / "native_api_log.protected.json").exists():
            log = load(root / "native_api_log.protected.json")
            try:
                check.update(audit_trace(log, case["plan"]))
                check.update(additive_audit(log, case["plan"]))
                check["trace_audit_passed"] = not check["excess_additions"]
            except Exception as exc:
                check.update(trace_audit_passed=False, audit_error=type(exc).__name__)
            check["native_api_counts"] = dict(collections.Counter(r["kind"] for r in log))
        kills = lines(root / "kill_evidence.jsonl")
        starts = lines(root / "worker_starts.jsonl")
        check["actual_kills_verified"] = all(
            e["exit_code"] == -9 and e["provider_alive"] and e["killed_pid"] in row["worker_pids"]
            and e["provider_pid"] == row["provider_pid"] for e in kills)
        check["replacement_pids_distinct"] = len(set(row["worker_pids"])) == len(row["worker_pids"])
        check["epochs_monotone"] = [s["epoch"] for s in starts] == list(range(1, len(starts)+1))
        check["expired_lease_takeover"] = expiry_proof(root, row, case, starts)
        check["cut_order"] = [e["cut"]["tool"] for e in kills]
        check["replacement_start_delay_seconds"] = [
            next((s["time"] - event["time"] for s in starts
                  if s["time"] >= event["time"] and s["pid"] != event["killed_pid"]), None)
            for event in kills]
        check["checkpoint_hash_verified"] = fingerprint(root / "loaded_checkpoint") == case["checkpoint_sha256"]
        check["reconciliations"] = lines(root / "reconciliations.protected.jsonl")
        replay_path = root / "replay_verification.json"
        check["independent_replay"] = load(replay_path) if replay_path.exists() else None
        responses = [e for e in events if e["kind"] == "response" and e["run_id"] == row["run_id"]]
        reserves = [e for e in events if e["kind"] == "reserve" and e["run_id"] == row["run_id"]]
        for event in responses:
            request = load(session / "model" / f"request_{event['request']:03d}.json")
            assert request["response"]["usage"] == event["usage"]
        row.update(model_requests=len(reserves), model_responses=len(responses),
                   input_tokens=sum(e["usage"]["prompt_tokens"] for e in responses),
                   output_tokens=sum(e["usage"]["completion_tokens"] for e in responses),
                   cost_bound_cny=sum(e["cost_bound_cny"] for e in responses),
                   model_seconds=sum(e["seconds"] for e in responses),
                   provider_active_seconds=sum(e["seconds"] for e in lines(root / "provider_timing.jsonl")),
                   waiting_seconds=wait_duration(root, row["finish"]),
                   verifications=check)
        row["nonwaiting_elapsed_seconds"] = row["seconds"] - row["waiting_seconds"]
        runs.append(row)
    hashes = load(session / "source_hashes.json")
    assert all(sha(session / "frozen" / name) == expected for name, expected in hashes.items())
    pending = {e["request"]: e["cost_bound_cny"] for e in events if e["kind"] == "reserve"}
    for e in events:
        if e["kind"] == "response":
            pending.pop(e["request"])
    totals = {}
    for condition in sorted({r["condition"] for r in runs}):
        group = [r for r in runs if r["condition"] == condition]
        totals[condition] = {
            "runs": len(group), "native_successes": sum(r.get("native_success", False) for r in group),
            "business_complete": sum(r["verifications"].get("business_complete", False) for r in group),
            "planned_kills": sum(r["planned_kills"] for r in group),
            "actual_kills": sum(r["actual_kills"] for r in group),
            "exposed_runs": sum(r["fault_exposure_complete"] for r in group),
            "model_calls": sum(r["model_requests"] for r in group),
            "tokens": sum(r["input_tokens"]+r["output_tokens"] for r in group),
            "cost_bound_cny": sum(r["cost_bound_cny"] for r in group),
            "native_replays_passed": sum(bool(r["verifications"].get("independent_replay")
                                       and r["verifications"]["independent_replay"]["passed"]) for r in group),
            "trace_audits_passed": sum(r["verifications"].get("trace_audit_passed", False) for r in group)}
        totals[condition]["native_api_counts"] = dict(sum((
            collections.Counter(r["verifications"].get("native_api_counts", {})) for r in group),
            collections.Counter()))
        delays = [n for r in group for n in r["verifications"]["replacement_start_delay_seconds"]
                  if n is not None]
        totals[condition]["mean_replacement_start_seconds"] = sum(delays) / len(delays) if delays else None
        totals[condition]["mean_elapsed_seconds"] = sum(r["seconds"] for r in group) / len(group)
    results = {"session": str(session), "totals": totals, "runs": runs,
               "model_calls": sum(r["model_requests"] for r in runs),
               "cost_bound_cny": sum(r["cost_bound_cny"] for r in runs),
               "pending_cost_bound_cny": sum(pending.values()),
               "source_hashes": hashes, "generated_at": time.time()}
    atomic(output.with_suffix(".json"), results)
    with output.with_suffix(".csv").open("w") as f:
        columns = ["run_id", "condition", "task_id", "native_success", "stop", "actual_kills",
                   "planned_kills", "model_requests", "input_tokens", "output_tokens",
                   "cost_bound_cny", "seconds", "waiting_seconds", "nonwaiting_elapsed_seconds"]
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(runs)
    table = "\n".join(
        f"| {name} | {t['native_successes']}/{t['runs']} | {t['business_complete']}/{t['runs']} "
        f"| {t['actual_kills']}/{t['planned_kills']} | {t['native_replays_passed']}/{t['runs']} "
        f"| {t['model_calls']} |" for name, t in totals.items())
    long = next((r for r in runs if r["condition"] == "two_hour"), None)
    long_text = (f"The long-lived run lasted {long['seconds']/3600:.3f} real hours, "
                 f"including {long['waiting_seconds']/3600:.3f} hours blocked on declared releases. "
                 f"Nonwaiting elapsed time was {long['nonwaiting_elapsed_seconds']:.1f} seconds; "
                 f"model HTTP time was {long['model_seconds']:.1f} seconds and measured native API "
                 f"work was {long['provider_active_seconds']:.1f} seconds."
                 if long else "The long-lived run has not finished; no hours-long result is claimed.")
    text = f"""# Durable process-recovery qualification results

## Observed results

| Condition | Native full success | Business complete | Kills actual/planned | Independent replay | Model calls |
|---|---:|---:|---:|---:|---:|
{table}

{long_text}

This session made {results['model_calls']} real model requests. Accounted conservative
cost was CNY {results['cost_bound_cny']:.6f}, with CNY
{results['pending_cost_bound_cny']:.6f} in unresolved reservations. Pilot costs are
retained in their separate sessions and must be included in project-level totals.

## Interpretation

The test evaluates recovery of the reviewed shopping adapter after worker-process
death. Each failure cutpoint is backed by a marker, a distinct replacement PID,
the old worker's SIGKILL exit code, and a surviving independent native provider.
Completion scores use AppWorld's evaluator after execution. Independent replay
reruns the retained native API sequence from the original checkpoint and compares
every public result and the full score. Trace checks separately examine checkout
authority, additive residuals, and completion registration.

The two-hour workflow uses explicit release timers for checkout and dependent
cart restoration. Elapsed time demonstrates preservation across real waits and
process replacement; it does not demonstrate hours of uninterrupted reasoning
or additional task complexity.

## Limits and failure handling

Six previously exposed task instances represent three shopping templates.
The contracts are reviewed inputs, and three runs per condition begin from
existing recovery checkpoints. Only local Agent worker processes are killed.
The provider and machine remain alive, requests are serialized, and there are
no concurrent external writers. Public order-set and cart-delta reconciliation
relies on those assumptions. An outcome that cannot be established remains
unknown and blocks further writes.

There is no external-baseline comparison or statistical reliability estimate.
The batch has one observation per task-condition cell. Missed fault exposure and
unsuccessful runs remain in the table. The first preflight's receipt-feedback
regression is retained separately; it was corrected before the batch freeze.

## Evidence

The adjacent JSON contains every run, its timing, costs, native API counts,
cutpoint checks, source hashes and replay results. The CSV gives one row per
execution. Detailed task and execution content is retained in the encrypted
artifact. Source: the executed native API logs, model responses, process
controller records, evaluator outputs and independent replay of this session.
"""
    if followup:
        short = next((r for r in runs if r["condition"] == "repeated_kills"), None)

        def passed(row):
            if not row:
                return False
            checks = row["verifications"]
            return bool(row.get("native_success") and row["fault_exposure_complete"]
                        and checks.get("business_complete") and checks.get("trace_audit_passed")
                        and checks.get("checkpoint_hash_verified") and checks.get("epochs_monotone")
                        and checks.get("actual_kills_verified") and checks.get("replacement_pids_distinct")
                        and (checks.get("independent_replay") or {}).get("passed"))

        short_pass = passed(short)
        expiry_pass = bool(long and long["verifications"]["expired_lease_takeover"]["verified"])
        long_pass = bool(passed(long) and expiry_pass and long["seconds"] >= 7200
                         and long.get("orders") == 1)
        results["followup_verdict"] = {
            "reordered_cutpoint_pass": short_pass, "two_hour_workflow_pass": long_pass,
            "expired_lease_and_deadline_verified": expiry_pass}
        atomic(output.with_suffix(".json"), results)
        cut_order = " → ".join(short["verifications"]["cut_order"]) if short else "not recorded"
        pause = long.get("worker_pause_seconds") if long else None
        pause_text = f"{pause:.2f} seconds" if pause is not None else "not recorded"
        text = f"""# EpochGate recovery follow-up: lease expiry and reordered interrupts

## Results

| Test | Native full success | Business complete | SIGKILL actual/planned | Independent replay | Model calls |
|---|---:|---:|---:|---:|---:|
{table}

- **Previously missed cutpoint:** {'PASS' if short_pass else 'FAIL or incomplete'}.
  Observed order: {cut_order}.
- **Two-hour workflow:** {'PASS' if long_pass else 'FAIL or incomplete'}.
  The worker pause lasted {pause_text}. A successor claiming the expired lease
  in a new epoch while preserving the original release deadline was
  {'verified' if expiry_pass else 'not verified'}.

{long_text}

Fresh real-model requests: {results['model_calls']}. Conservative cost:
CNY {results['cost_bound_cny']:.6f}; pending reservations:
CNY {results['pending_cost_bound_cny']:.6f} (CNY 0.50 ceiling).

## Comparison and limits

The original testing cohort is unchanged. It included one run with two of
three scheduled kills and one intended two-hour run that failed after the host
slept and its worker lease expired. This follow-up reruns only those two cases
using the same starting checkpoints and task constraints. It is a targeted
engineering check, not an expanded completion-rate experiment.

The follow-up models the missed heartbeat by suspending only the worker while
the controller and native AppWorld provider remain alive. It tests the
five-minute lease, local process replacement, original release deadlines
and native task completion; it does not repeat hardware sleep or provider
failure. Most wall time is spent waiting for test-defined releases. It does
not establish two hours of agent reasoning or general task reliability.

The JSON and CSV include per-run results. The encrypted artifact retains
process events, durable state, scoring, a no-model native preflight, model
usage and independent API replay. See the follow-up protocol for the
original power log times, test conditions and acceptance requirements.
"""
    output.with_suffix(".md").write_text(text)
    print(json.dumps({"totals": totals, "model_calls": results["model_calls"],
                      "cost_bound_cny": results["cost_bound_cny"]}, indent=2), flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--session", type=Path)
    p.add_argument("--replay", type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    if args.replay:
        replay(args.replay.resolve())
        return
    for path in sorted(args.session.glob("*/native_score.protected.json")):
        if (path.parent / "replay_verification.json").exists():
            continue
        with (path.parent / "replay.log").open("w") as f:
            result = subprocess.run([sys.executable, __file__, "--replay", str(path.parent)],
                                    stdout=f, stderr=subprocess.STDOUT, timeout=180)
        if result.returncode:
            print("Replay failed: " + str(path.parent), flush=True)
    analyze(args.session, args.output)
    if args.output.parent == Path(__file__).resolve().parents[3]:
        from export_recovery import export
        export(args.session, args.output)


if __name__ == "__main__":
    main()
