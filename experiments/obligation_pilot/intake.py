"""Real API task-contract intake on recorded AppWorld recovery episodes.

This is an intake diagnostic, not a live task-success benchmark. No evaluator
snapshots, continuation calls, hidden tests or historical labels enter the model.
"""
import argparse
from dataclasses import asdict
from pathlib import Path
import csv
import json
import sys

from budget import BudgetClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages/runtime/src"))
from epochgate_runtime.obligation_proposals import PublicProposalClient
from epochgate_runtime.goal_bindings import bind_goals, proposal_record

SLOTS = ("38", "47", "92", "144", "185", "37", "169", "181")


def redact(value):
    if isinstance(value, dict):
        return {k: ("[OMITTED_CREDENTIAL]" if any(s in k.lower() for s in
                     ("password", "token", "cvv", "card_number")) else redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def prepare(corpus, native_data):
    public = corpus / "data"
    protected = public / "protected"
    tasks = {}
    conflicts = {}
    for f in sorted((protected / "labels/packets").glob("*.json")):
        for r in json.load(f.open()):
            if str(r["slot"]) in tasks and tasks[str(r["slot"])] != r.get("task"):
                conflicts.setdefault(str(r["slot"]), []).append(f.name)
            tasks[str(r["slot"])] = r.get("task", "")
    rows = {r["slot"]: r for r in csv.DictReader((public / "sample/partial_confirmation.csv").open())}
    controls = {}
    for f in (protected / "counterfactual/early_calls_main").glob("_controls*.json"):
        for r in json.load(f.open()):
            controls[r["key"]] = r
    episodes = []
    for slot in SLOTS:
        row = rows[slot]
        key = row["episode_id"].replace("/", "~").replace("|", "__")
        source = protected / "counterfactual/early_calls_main" / (key + ".jsonl")
        calls = [json.loads(s) for s in source.read_text().splitlines()]
        calls = [r for r in calls if r["phase"] in {"prefix", "block"}]
        # Account passwords, tokens and unrelated response fields are unnecessary
        # for drafting obligation identity. Keep actual public product observations.
        evidence = []
        for call in calls:
            if call["api"] in {"amazon.login", "supervisor.show_account_passwords"}:
                continue
            if call["api"].startswith(("amazon.", "phone.", "todoist.", "file_system.")) or call["api"] in {
                    "supervisor.show_addresses", "supervisor.show_payment_cards"}:
                entry = {k:call.get(k) for k in ("i","phase","api","args","ok","response","error")}
                entry["args"] = redact(entry["args"])
                if isinstance(entry["response"], str):
                    try:
                        entry["response"] = json.dumps(redact(json.loads(entry["response"])))
                    except json.JSONDecodeError:
                        pass
                evidence.append(entry)
        # Preserve a bounded suffix and mark missing/truncated evidence explicitly.
        selected = evidence[-10:]
        if len(json.dumps(selected).encode()) > 12000:
            selected = evidence[-5:]
        task = tasks[slot]
        native = native_data / "data/tasks" / row["task_id"] / "specs.json"
        native_verified = native.is_file()
        if native_verified:
            task = json.load(native.open())["instruction"]
        sources = {"task": task}
        for call in selected:
            sources[f"observed_call_{call['i']}"] = json.dumps(call, ensure_ascii=False)
        sources["evidence_metadata"] = json.dumps({
            "credentials": "Omitted for privacy; host authenticates separately. Omission is not evidence of missing authorization.",
            "selected_observations": len(selected), "omitted_observations": len(evidence)-len(selected),
            "recorded_response_character_limit": 1500,
            "absence_claims": "A truncated result or suffix cannot establish candidate or account absence.",
            "additional_public_reads": "Available in native environment; not included in this historical suffix."})
        episodes.append({"slot": slot, "episode_id": row["episode_id"], "key": key,
                         "task_id": row["task_id"], "sources": sources,
                         "native_task_verified": native_verified,
                         "packet_conflict": slot in conflicts,
                         "observations_total": len(evidence),
                         "observations_included": len(selected),
                         "replay_control": {k:controls.get(key, {}).get(k)
                            for k in ("ctl_snapB","ctl_hist","ctl_fail","replay_mismatch")},
                         "diagnostic_only": True})
    if len({e["task_id"] for e in episodes}) != 8:
        raise ValueError("The intake sample must contain eight distinct tasks")
    return episodes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--native-data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cap", type=float, default=3.0)
    parser.add_argument("--native-contracts", action="store_true")
    parser.add_argument("--goal-mode", action="store_true")
    parser.add_argument("--public-evidence", type=Path)
    parser.add_argument("--slots", nargs="+", choices=SLOTS)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    episodes = prepare(args.corpus, args.native_data)
    (args.output / "episodes.protected.json").write_text(json.dumps(episodes, indent=2))
    client = BudgetClient(args.output / "model", cap=args.cap)
    before = client.balance()
    (args.output / "balance_before.json").write_text(json.dumps(before))
    outputs = []
    evidence = json.load(args.public_evidence.open()) if args.public_evidence else {}
    tools = [
        {"name": "amazon.add_product_to_cart", "semantics":
         "Adds a positive quantity to the current cart. Cart contents can later "
         "be cleared by a successful order. It does not itself place an order. "
         "A proposed cart target is an intermediate state and requires explicit "
         "phase support; a task purchase quantity is not a cumulative cart-add budget."}]
    if args.native_contracts:
        tools = []
        for app, names in (
            ("amazon", ("add_product_to_cart", "place_order", "show_cart", "show_order",
                        "show_orders", "add_gift_wrapping_to_product", "show_payment_cards",
                        "show_addresses")),
            ("file_system", ("create_file",))):
            docs = json.load((args.native_data / "data/api_docs/standard" / (app+".json")).open())
            for name in names:
                doc = docs[name]
                tools.append({"name":app+"."+name,
                              "description":doc["description"],
                              "parameters":doc["parameters"]})
    for episode in episodes:
        if args.slots and episode["slot"] not in args.slots:
            continue
        path = args.output / f"draft_{episode['slot']}.protected.json"
        if path.exists():
            outputs.append(json.load(path.open()))
            continue
        run_id = "intake-slot-" + episode["slot"]
        proposal = PublicProposalClient(lambda prompt, payload: client.complete(
            prompt, payload, run_id=run_id, max_tokens=2048))
        try:
            if args.goal_mode:
                # Goal interpretation does not require credentials or resource IDs.
                draft = proposal.goals({k: episode["sources"][k] for k in ("task", "evidence_metadata")})
                bindings = bind_goals(draft, evidence.get(episode["slot"], {}))
                result = {"slot":episode["slot"], "task_id":episode["task_id"],
                          **proposal_record(draft, bindings)}
            else:
                draft = proposal.draft(episode["sources"], tools)
                result = {"slot":episode["slot"], "task_id":episode["task_id"], "draft":asdict(draft)}
        except Exception as exc:
            result = {"slot":episode["slot"], "task_id":episode["task_id"], "error":type(exc).__name__}
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2))
        outputs.append(result)
        print(json.dumps({"slot":episode["slot"],"task_id":episode["task_id"],
                          "valid_drafts":len(result.get("draft",{}).get("proposed",[])),
                          "preserved_goals":len(result.get("goal_draft",{}).get("goals",[])),
                          "unresolved":len(result.get("draft",{}).get("unresolved",[])),
                          "error":result.get("error"),
                          "cny_upper_bound":round(client.used+client.pending,6)}),flush=True)
    after = client.balance()
    (args.output / "balance_after.json").write_text(json.dumps(after))
    (args.output / "drafts.protected.json").write_text(json.dumps(outputs,indent=2))
    print("COMPLETED",len(outputs),"real task-intake attempts",flush=True)


if __name__ == "__main__":
    main()
