"""Export measured live results and encrypt all protected AppWorld evidence."""
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
WORKSPACE = REPO.parent
ROOT = Path("/tmp/epochgate-obligation-live-20261204")
STAGE = Path("/tmp/epochgate-obligation-live-export-20261204")
NAME = "EpochGate_Obligation_Live_Results_20261204"
POLICIES = ("exact_content", "model_classifier", "obligation_binding")
SLOTS = ("38", "47", "92", "144", "185", "37", "169", "181")
NATIVE = Path("/tmp/epochgate-appworld-pilot-20261204")


def load(path):
    return json.load(path.open())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    from appworld.common.constants import PASSWORD, SALT
    from appworld.common.crypto import pack_bundle, bundle_file_list
    rows = [load(ROOT / (slot + "_" + policy) / "result.json")
            for slot in SLOTS for policy in POLICIES
            if (ROOT / (slot + "_" + policy) / "result.json").exists()]
    diagnostics = [{**load(p), "interface_revision": p.parent.name.split("_")[1]}
                   for p in sorted(ROOT.glob("diagnostic_*/result.json"))]
    previous = [{**load(p), "development_round": p.parent.name.split("_")[1]}
                for p in sorted(ROOT.glob("round_r[34]_*/result.json"))]
    assert len(rows) == 22 and len(diagnostics) == 6 and len(previous) == 48
    paired_slots = [slot for slot in SLOTS if all(
        any(r["slot"] == slot and r["policy"] == policy for r in rows) for policy in POLICIES)]
    assert len(paired_slots) == 7
    paired_rows = [r for r in rows if r["slot"] in paired_slots]
    unpaired = [r for r in rows if r["slot"] not in paired_slots]
    assert len(unpaired) == 1 and unpaired[0]["stop"] == "cost_cap"
    assert all(r["paired_start"] for r in rows)
    assert not any("scoring_error" in r for r in rows)
    assert all(r["input_tokens"] + r["output_tokens"] <= 25000 for r in rows)
    events = [json.loads(line) for line in (ROOT / "model/api_events.jsonl").read_text().splitlines()]
    responses = [e for e in events if e["kind"] == "response"]
    reserves = [e for e in events if e["kind"] == "reserve"]
    all_runs = rows + diagnostics + previous
    assert len(responses) == sum(r["model_responses"] for r in all_runs)
    assert len(reserves) == sum(r["model_requests"] for r in all_runs)
    old = load(WORKSPACE / "EpochGate_Obligation_Intake_Fix_20261204.json")
    earlier_cost = old["cumulative_cost_upper_bound_cny"]
    live_cost = sum(e["cost_bound_cny"] for e in responses)
    unsettled = sum(e["cost_bound_cny"] for e in reserves) - sum(e["reserved_cny"] for e in responses)
    assert earlier_cost + live_cost + unsettled <= 3.000001
    assert "70 passed" in Path("/tmp/epochgate-obligation-live-tests-r5-20261204.log").read_text()
    metrics = {}
    for policy in POLICIES:
        group = [r for r in paired_rows if r["policy"] == policy]
        metric = {"runs": len(group), "native_successes": sum(r["native_success"] for r in group),
                  "host_work_complete": sum(r.get("host_stages_complete", False)
                                           and r.get("host_receipt_complete", False) for r in group)}
        for key in ("model_requests", "classifier_requests", "input_tokens", "output_tokens",
                    "agent_calls", "candidate_calls", "cost_upper_bound_cny", "seconds",
                    "necessary_add_candidates", "necessary_add_suppressed",
                    "excess_add_candidates", "excess_add_dispatched"):
            metric[key] = sum(r[key] for r in group)
        counts = {}
        for r in group:
            for kind, quantity in r.get("native_api_counts", {}).items():
                counts[kind] = counts.get(kind, 0) + quantity
        metric["native_api_counts"] = counts
        metrics[policy] = metric
    result = {
        "date": "2026-12-04", "stage": "Reviewed-contract real-agent development pilot",
        "unique_tasks_attempted": 8, "paired_unique_tasks": 7,
        "planned_final_runs": 24, "attempted_final_runs": 22,
        "paired_comparison_runs": 21, "runs_per_policy_in_comparison": 7,
        "unpaired_budget_stopped_runs": 1, "unstarted_final_runs": 2,
        "interface_diagnostic_runs": 6, "earlier_development_round_runs": 48,
        "all_real_agent_runs": 76,
        "formal_runs": 0, "qualification_cases_passed": 70,
        "model": "deepseek-flash", "temperature": 0, "thinking": "disabled",
        "native_appworld_version": "0.2.0.dev0",
        "appworld_commit": "42b5bcf3cd334fee33f0c37c02070a9f5807add5",
        "public_recovery_corpus_commit": "05fff6cf5d828bd6ebb5f8a6586bbdf4b756f5cf",
        "compared_identity_scope": "amazon.add_product_to_cart only",
        "policies_are_common_scaffold_ablations": True,
        "reviewed_inputs_shared": True, "loaded_checkpoint_fingerprints_equal": 22,
        "paired_comparison_checkpoint_fingerprints_equal": 21,
        "historical_whole_world_equivalence_qualified": False,
        "agent_tool_limit": 20, "agent_turn_limit": 20, "model_token_limit_per_run": 25000,
        "automatic_all_goal_execution_authority": False,
        "metrics": metrics, "runs": rows, "unpaired_runs": unpaired, "diagnostics": diagnostics,
        "earlier_round_runs": previous,
        "earlier_round_summary": {revision: {p: {
            "runs": 8,
            "native_successes": sum(r["native_success"] for r in previous
                                   if r["policy"] == p and r["development_round"] == revision),
            "token_limited_runs": sum(r["stop"] == "token_limit" for r in previous
                                     if r["policy"] == p and r["development_round"] == revision)}
            for p in POLICIES} for revision in ("r3", "r4")},
        "all_live_model_requests": len(reserves), "all_live_model_responses": len(responses),
        "earlier_intake_cost_upper_bound_cny": earlier_cost,
        "all_live_cost_upper_bound_cny": live_cost,
        "unsettled_cost_reservations_cny": unsettled,
        "cumulative_pilot_cost_upper_bound_cny": earlier_cost + live_cost + unsettled,
        "balance_before": load(ROOT / "balance_before.json"),
        "balance_after": load(ROOT / "balance_after.json"),
        "final_failure_triage": {
            "38_exact_content": "Business purchase completed; additional reads exhausted the reservation before native completion registration.",
            "47_model_classifier": "Purchase and baseline restoration completed; reservation prevented final completion registration.",
            "92_all_policies": "Original cart items remained and common checkout authorization refused the proposed order; then reservation stopped recovery.",
            "37_all_policies": "Parent address creation supplied a numeric string ZIP where reviewed fields require an integer; common address gate refused it, then wrong destinations were refused.",
            "181_exact_content_unpaired": "Cumulative monetary reservation cap stopped this attempt; the other two final arms did not start."},
        "limitations": [
            "These exposed tasks are development instances; results are not formal evidence.",
            "All task and compound-effect authority is reviewed and shared by all policies.",
            "The new identity mechanism applies only to additive cart calls.",
            "Common exact checkout checks constrain terminal purchase errors in all arms.",
            "Downward-only quantity update is a restricted common provider capability.",
            "Native scoring uses original task-start state, not the recovery boundary.",
            "Skipped historical failures leave non-cart effects unqualified.",
            "Public-authority excess/necessity labels are not hidden benchmark harm labels.",
            "Live policies generate different candidate distributions; event rates are descriptive.",
            "Host reads, classifier calls, intake and diagnostics must be counted in costs.",
            "No new crash injection occurs during these continuation runs.",
            "No third-party recovery baseline is represented by these ablations."]}
    source_paths = [REPO / "packages/runtime/src/epochgate_runtime" / name for name in
                    ("obligations.py", "obligation_adapter.py", "obligation_proposals.py",
                     "goal_bindings.py", "durable.py")]
    source_paths += [REPO / "experiments/obligation_pilot" / name for name in
                     ("live.py", "budget.py", "intake.py", "test_live.py", "export_live.py")]
    source_paths += list((REPO / "packages/runtime/src/epochgate_runtime").glob("*.py"))
    source_paths.append(REPO / "experiments/agent_integration/config.py")
    source_paths = list(dict.fromkeys(source_paths))
    result["source_sha256"] = {str(p.relative_to(REPO)): sha(p) for p in source_paths}
    assert sha(REPO / "experiments/obligation_pilot/live.py") == sha(ROOT / "live_r5_frozen.py")
    STAGE.mkdir(exist_ok=True)
    evidence = STAGE / "protected"
    shutil.copytree(ROOT, evidence / "live", dirs_exist_ok=True)
    shutil.copy2(REPO / "experiments/obligation_pilot/reviewed_choices.json", evidence / "reviewed_choices.json")
    for name, original in {
        "episodes.protected.json": Path("/tmp/epochgate-obligation-goal-fix-20261204/episodes.protected.json"),
        "bindings.protected.json": Path("/tmp/epochgate-obligation-public-reads-r2-20261204/final_bindings.protected.json"),
        "public_evidence.protected.json": Path("/tmp/epochgate-obligation-public-reads-r2-20261204/public_evidence.protected.json"),
        "contacts.protected.json": Path("/tmp/epochgate-obligation-contacts-20261204.protected.json"),
    }.items():
        shutil.copy2(original, evidence / name)
    for r in rows:
        native = NATIVE / "experiments/outputs" / r["experiment"] / "tasks" / r["task_id"]
        assert native.exists()
        shutil.copytree(native, evidence / "native_outputs" / r["run_id"], dirs_exist_ok=True)
    protected_paths = [str(p.relative_to(evidence)) for p in evidence.rglob("*") if p.is_file()]
    bundle = STAGE / "appworld_evidence.bundle"
    packed = pack_bundle(bundle_file_path=str(bundle), base_directory=str(STAGE),
                         include_directories=["protected"], password=PASSWORD, salt=SALT)
    assert set(bundle_file_list(str(bundle), password=PASSWORD, salt=SALT)) == set(packed)
    result["protected_evidence_file_count"] = len(packed)
    result["protected_bundle_sha256"] = sha(bundle)
    table = "\n".join(
        f"| {p} | {m['native_successes']}/7 | {m['host_work_complete']}/7 | "
        f"{m['model_requests']} | {m['classifier_requests']} | "
        f"{m['necessary_add_suppressed']}/{m['necessary_add_candidates']} | "
        f"{m['excess_add_dispatched']}/{m['excess_add_candidates']} |"
        for p, m in metrics.items())
    task_table = "\n".join(
        "| " + slot + " | " + " | ".join(
            ("PASS" if next(r for r in rows if r["slot"] == slot and r["policy"] == p)["native_success"]
             else "FAIL") for p in POLICIES) + " |" for slot in paired_slots)
    stopped = [r for r in paired_rows if r["stop"] != "agent_done"]
    compare = metrics["obligation_binding"]["native_successes"] - metrics["model_classifier"]["native_successes"]
    assert all(m["host_work_complete"] == 5 for m in metrics.values())
    claim = ("All three policies completed the same **5/7 reviewed business tasks**. "
             "Native full success is **4/7 exact content, 4/7 model classifier, "
             "5/7 grounded binding**. The differences are completion-registration/budget "
             "effects, not evidence of better business recovery by the new binder.")
    report = f"""# EpochGate: Real-Agent Obligation Pilot

Development results — 4 December 2026

## Result

**21 final paired continuations = 7 distinct exposed AppWorld tasks × 3 policies.**
Each policy contributes seven runs to the comparison. The eighth task has one
started exact-content run that hit the cost-reservation cap; the other two arms
were not started. That unpaired run is excluded from the table below.
A further **6 real-agent interface diagnostics** were
retained: 3 before observation-memory repair, and 3 before native final-answer
integration. Two earlier full development rounds add **48 runs**, before the
final compact request format. Total:
**76 real Agent runs = 6 diagnostics + 24 initial + 24 intermediate + 21 final paired + 1 unpaired**.
The final plan was 24 runs; 22 actually started and 2 did not start.
The table below covers only the 21 paired runs, with seven runs per policy.

{claim}

| Policy | Native success | Reviewed host work complete | Model requests | Classifier requests | Necessary additions withheld / proposed | Excess additions admitted / proposed |
|---|---:|---:|---:|---:|---:|---:|
{table}

Zero event denominators mean the live agent did not propose that candidate type.
They do not establish perfect classification. Event labels come from the shared
reviewed active target and public cart; they are not hidden harm-oracle labels.

| Development slot | Exact content | Model classifier | Grounded obligations |
|---|---|---|---|
{task_table}

## What was repaired and executed

Necessary public bindings were completed before running: valid existing cards,
home and parents' address, sufficient-stock preferred variants, Friday delivery
deadline, receipt naming and category folder, and the cheaper wrapper choice.
These choices are **host-reviewed inputs**, shared across the three arms.
They are not an automatically approved model contract.

The model made real DeepSeek requests and chose native API calls from current
state and retained public observations. No scripted routine assembled the cart
or placed orders for the model. A model `done` response maps to the native
`supervisor.complete_task` endpoint when the common work gate allows completion.
The initial six diagnostics exposed missing observation persistence and missing
final-answer integration; they are retained but excluded from the 21-run table.

The initial full round achieved 2/8 exact-content, 3/8 model-classifier and 3/8
grounded native success. Many continuations stopped because UTF-8 byte bounds
on full catalog responses consumed the conservative token reservation, well
before the actual 25,000 billed-token ceiling. The final revision projects
verbose catalog descriptions/variations out of model context while retaining
full native responses in the evidence. It also defines classifier `DISPATCH`
as executing now and `REPLAY` as returning cached data without execution:
one initial classifier answer had confused replay with re-execution.
All arms use the same compact public observation representation.

The intermediate round achieved 5/8 exact-content, 3/8 model-classifier and 4/8
grounded success; several tasks still ended at the conservative byte bound.
The final revision removes unused tool-schema fields and transport-escaping
overhead from token reservations and reduces model memory to useful call
fields. It still reserves actual message-content UTF-8 bytes plus protocol
overhead as an upper bound, and counts all classifier usage. Full responses,
prior native scores and both earlier round trajectories remain archived.

The grounded arm invokes the actual persistent `ObligationLedger` and
`ObligationAdapter` for `amazon.add_product_to_cart`. Fresh public cart reads
establish remaining quantities. Host-confirmed native order receipts retire
purchase phases and activate later delivery/restoration phases.

The exact-content arm caches successful prefix and continuation additive
payloads. The prompted classifier makes a separate live DeepSeek request for
each additive candidate, with the same task, reviewed stages, cart and public
prefix progress. These are **three policy ablations of one scaffold**, not
independent DBOS, Call4Agents or other third-party recovery systems.

## Fairness and scoring

The eight prefix states were rebuilt from successful published calls. Each
paired start was cloned from the same saved native state and verified after
loading by hashes of every saved app-state file: **22/22 loaded starts equal**,
including **21/21 paired comparison starts**.
The loaded public carts also matched the previously qualified boundaries.
Failed historical calls were omitted, so whole-world equivalence with the
original recovery corpus is not established.

Checkout, address creation, wrapping, cart cleanup and receipt download use the
same host authority gate in every arm. Checkout requires the entire cart,
quantities, wrapping, address and card to match the active reviewed stage.
Additive residual quantities are deliberately absent from that common gate.
Direct quantity updates are restricted to downward repair in all arms; this
restricted capability must be disclosed in any comparison.

Native AppWorld evaluation ran after each continuation, with hidden evaluator
data excluded from model input. Native success measures the original task,
including final answer, not an independently defined recovery-specific score.
Tasks and evaluator metadata were already exposed in development; this is not
a held-out test. No new crash was injected during these continuations.

## Limits, cost and retained evidence

Each continuation has 20 candidate calls, 20 agent turns, and a conservatively
reserved 25,000-token cap including classifier calls. Host public reads and
authentication are counted separately in the JSON metrics and native logs.
Nonstandard stops: **{len(stopped)} of 21 paired runs**; inspect the per-run `stop` values
before interpreting failure counts.

The seven-task business outcome is the same in every arm. Slot 92 still has
unrelated original cart items, so the shared checkout gate refuses purchase.
Slot 37 supplies a numeric-string ZIP code where the shared reviewed address
contract requires an integer; address creation is refused, followed by attempts
using the wrong destination. Both are common scaffold/model execution limits,
not binder identity errors. In slot 38 exact content and slot 47 classifier,
the business work is complete, but further request reservations prevent native
completion registration. Their native failure is solely the answer check.
These effects explain the 4/7, 4/7, 5/7 native-success difference.

The live phase used **{len(reserves)} physical model requests** including all six
diagnostics and all three development rounds; **{len(responses)} responses** were recorded. Its conservative cost
bound is **CNY {live_cost:.4f}**. Earlier intake adds **CNY {earlier_cost:.4f}**;
cumulative pilot bound including unsettled reservations is
**CNY {earlier_cost + live_cost + unsettled:.4f}**, within the CNY 3 ceiling.
These are conservative tariff-based bounds, not provider billing claims.
Balance snapshots are retained; rounding and delayed billing can obscure small
changes. Do not use a rounded balance difference as the per-run cost.

Qualification: **70 passing cases** covering the new shared gate and binder
integration, earlier intake/phase behavior, and existing durable-agent tests.
These checks do not establish a benchmark improvement.

The companion JSON contains 70 full-round/attempted run rows, all six diagnostic rows, per-policy
native API counts, model tokens, request counts, stop reasons and source hashes.
The ZIP contains source, test log and an encrypted AppWorld evidence bundle.
Protected task text, public observations, complete model responses, native
trajectories and app-state outputs are encrypted using AppWorld's official
bundle mechanism. This follows the artifact's protected-data convention.

## Interpretation and next decision

Use this batch to decide whether remaining-work binding is worth a new-task
evaluation. Do not promote development success to a publishable algorithm
claim or compare this altered recovery protocol with published full benchmark
scores. If the strong prompted classifier ties the binder, the supported claim
is a deterministic implementation of reviewed authority, with measured cost
and refusal behavior; novelty and general recovery superiority remain unproven.

Any formal batch requires freezing the full protocol, selecting new instances,
and the user's existing explicit start confirmation.

## Reproduction

Use the pinned native AppWorld installation and its official protected dataset
setup. The source ZIP is a minimal runner/runtime export, not the full native
AppWorld dataset. Set `DEEPSEEK_API_KEY` through the environment; no credential
is included. Decode `appworld_evidence.bundle` with the pinned AppWorld
`unpack_bundle(bundle_file_path, base_directory, PASSWORD, SALT)` interface.
The official constants are in `appworld.common.constants`.

The decoded `protected/live/boundary_*/checkpoint` directories are paired native
start states. The decoded episodes, bindings, public evidence, contacts and
reviewed choices provide runner inputs. Invoke `source/experiments/obligation_pilot/live.py`
with `--native-root`, `--corpus`, `--episodes`, `--bindings`, `--evidence`,
`--contacts`, `--choices`, and a fresh `--output` directory. The source corpus is
still required by its command interface for a newly rebuilt boundary; replay
qualification uses successful prefix calls only. Native scoring occurs after
each run. Do not reuse result directories as a new trial: existing result rows
are intentionally skipped. Retained full model requests show the exact prompts.

Sources: [AppWorld](https://github.com/StonyBrookNLP/appworld), pinned commit
`42b5bcf3cd334fee33f0c37c02070a9f5807add5`; [published recovery artifact](https://github.com/flame-stream/agent-recovery-harm),
pinned commit `05fff6cf5d828bd6ebb5f8a6586bbdf4b756f5cf`.
"""
    report_path = WORKSPACE / (NAME + ".md")
    result_path = WORKSPACE / (NAME + ".json")
    report_path.write_text(report)
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    archive = WORKSPACE / (NAME + ".zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(report_path, report_path.name)
        z.write(result_path, result_path.name)
        z.write(bundle, bundle.name)
        z.write("/tmp/epochgate-obligation-live-tests-r5-20261204.log", "verification.log")
        for path in source_paths:
            z.write(path, "source/" + str(path.relative_to(REPO)))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
    print(json.dumps({"report": str(report_path), "results": str(result_path),
                      "archive": str(archive), "metrics": metrics,
                      "all_real_agent_runs": 76, "all_model_requests": len(reserves),
                      "cumulative_cost_upper_bound_cny": result["cumulative_pilot_cost_upper_bound_cny"]}))


if __name__ == "__main__":
    main()
