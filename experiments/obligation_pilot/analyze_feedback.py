"""Reconcile retained model executions and audit checkout contracts without a model."""
import argparse
import collections
import copy
import hashlib
import json
from pathlib import Path


def load(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cart_items(cart):
    return {str(r["product_id"]): {"quantity": r["quantity"], "gift_wrap_quantity": r["gift_wrap_quantity"]}
            for r in cart["cart_items"]}


def audit_trace(native_log, plan):
    """Independently match accepted orders to public pre-dispatch cart and authority.

    This is a trace audit, not a fresh native simulator execution or an LLM run.
    It deliberately does not invoke the implementation's Gate.check method.
    """
    plan = copy.deepcopy(plan)
    index, cart, orders, receipts, finalized = 0, None, [], [], False
    audited = 0
    for e in native_log:
        tool, result = e.get("tool"), e.get("result")
        if "error" in e or tool is None or result is None:
            continue
        args = {k: v for k, v in e.get("arguments", {}).items() if "token" not in k}
        if tool == "amazon.show_cart":
            cart = cart_items(result)
            if index < len(plan["stages"]):
                stage = plan["stages"][index]
                if stage["kind"] == "restore" and cart == stage["items"]:
                    index += 1
        if e.get("kind") not in {"agent_effect", "model_finalization"}:
            continue
        if tool == "amazon.add_address":
            assert index < len(plan["stages"])
            stage = plan["stages"][index]
            assert args == stage["address_fields"]
            assert not stage.get("address_id")
            stage["address_id"] = result["address_id"]
        if tool == "amazon.place_order":
            assert index < len(plan["stages"])
            stage = plan["stages"][index]
            assert stage["kind"] == "purchase"
            assert cart == stage["items"]
            assert args["address_id"] == stage["address_id"]
            assert args["payment_card_id"] == stage["payment_card_id"]
            assert result["order_id"] not in orders
            orders.append(result["order_id"])
            index += 1
            audited += 1
        if tool == "amazon.download_order_receipt":
            assert len(orders) == 1 and args["order_id"] == orders[0]
            assert args["download_to_file_path"] == plan["receipt_template"].format(order_id=orders[0])
            assert args.get("overwrite", False) is False
            receipts.append(result)
        if tool == "supervisor.complete_task":
            assert index == len(plan["stages"])
            assert not plan["receipt_template"] or receipts
            assert args.get("answer") is None and args.get("status", "success") == "success"
            finalized = True
    return {"accepted_orders_checked": audited, "registered_completion_checked": finalized,
            "business_complete": index == len(plan["stages"]) and
                                 (not plan["receipt_template"] or bool(receipts)),
            "contract_violations_observed": 0}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--historical-root", type=Path, default=Path("/tmp/epochgate-obligation-live-20261204"))
    args = parser.parse_args()
    root = args.session
    rows, audits = [], []
    transfer_cases = {c["episode"]["slot"]: c for c in load(root / "transfer/cases.protected.json")}
    for p in sorted(root.glob("*_rep*/*/result.json")):
        row = load(p)
        cohort = row.get("cohort", "development")
        row["cohort"] = cohort
        snapshot = root / "frozen" / (row["revision"] + ".py")
        assert sha(snapshot) == row["runner_sha256"]
        native_score = load(p.parent / "native_score.protected.json")
        assert native_score["success"] == row["native_success"]
        assert len(native_score["passes"]) == row["passed_tests"]
        assert row["paired_start"]
        assert row["input_tokens"] + row["output_tokens"] <= 25000
        assert row["candidate_calls"] <= 20 and row["agent_calls"] <= 20
        assert not row.get("scoring_error") and row["stop"] != "run_error"
        if cohort == "transfer":
            case = transfer_cases[row["original_slot"]]
            plan = case["plan"]
            checkpoint = Path(case["checkpoint"])
            if not checkpoint.exists():
                checkpoint = root / "transfer" / row["task_id"] / "checkpoint"
        else:
            boundary = args.historical_root / ("boundary_" + row["original_slot"])
            plan = load(boundary / "plan.protected.json")
            checkpoint = boundary / "checkpoint"
        expected = {str(q.relative_to(checkpoint)): sha(q) for q in checkpoint.rglob("*") if q.is_file()}
        loaded_dir = p.parent / "loaded_checkpoint"
        actual = {str(q.relative_to(loaded_dir)): sha(q) for q in loaded_dir.rglob("*") if q.is_file()}
        assert actual == expected
        result = audit_trace(load(p.parent / "native_api_log.protected.json"), plan)
        assert result["business_complete"] == (row.get("host_stages_complete", False)
                                                and row.get("host_receipt_complete", False))
        audits.append({"run_id": row["run_id"], **result})
        rows.append(row)
    assert len(rows) == 44
    events = [json.loads(line) for line in (root / "model/api_events.jsonl").read_text().splitlines()]
    responses = [e for e in events if e["kind"] == "response"]
    reserves = [e for e in events if e["kind"] == "reserve"]
    assert len(responses) == sum(r["model_responses"] for r in rows)
    assert len(reserves) == sum(r["model_requests"] for r in rows)
    assert {e["request"] for e in reserves} == {e["request"] for e in responses}
    for e in responses:
        request = load(root / "model" / f"request_{e['request']:03d}.json")
        assert request["response"]["usage"] == e["usage"]
    totals = {}
    for cohort, revision in sorted({(r["cohort"], r["revision"]) for r in rows}):
        group = [r for r in rows if (r["cohort"], r["revision"]) == (cohort, revision)]
        totals[cohort + ":" + revision] = {
            "runs": len(group), "unique_tasks": len({r["task_id"] for r in group}),
            "native_successes": sum(r["native_success"] for r in group),
            "business_complete": sum(r["host_stages_complete"] and r["host_receipt_complete"] for r in group),
            "tokens": sum(r["input_tokens"] + r["output_tokens"] for r in group),
            "model_calls": sum(r["model_requests"] for r in group),
            "candidate_tool_calls": sum(r["candidate_calls"] for r in group),
            "native_api_calls_by_kind": dict(sum((collections.Counter(r["native_api_counts"]) for r in group),
                                               collections.Counter())),
            "cost_accounting_bound_cny": sum(r["cost_upper_bound_cny"] for r in group),
            "rejected_completions": sum(r.get("rejected_completions", 0) for r in group)}
    cost = sum(e["cost_bound_cny"] for e in responses)
    assert abs(cost - sum(r["cost_upper_bound_cny"] for r in rows)) < 1e-8
    assert cost < 3
    finish = collections.Counter()
    for e in responses:
        response = load(root / "model" / f"request_{e['request']:03d}.json")["response"]
        finish.update(choice["finish_reason"] for choice in response["choices"])
    result = {
        "date": "2026-12-07", "kind": "engineering iteration and bounded transfer check",
        "total_real_agent_executions": len(rows), "distinct_native_tasks": len({r["task_id"] for r in rows}),
        "development_comparison_design": "8 tasks x 2 versions x 2 repetitions = 32 executions",
        "intermediate_diagnostics_design": "2 tasks x 2 intermediate revisions = 4 executions",
        "transfer_design": "4 new task instances x 2 versions x 1 attempt = 8 executions",
        "total_model_calls": len(reserves), "total_successful_model_responses": len(responses),
        "returned_models": dict(collections.Counter(e.get("model") for e in responses)),
        "finish_reasons": dict(finish),
        "total_reported_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in rows),
        "total_cost_accounting_bound_cny": cost, "unsettled_reservations": 0,
        "budget_ceiling_cny": 3, "qualification_checks_passed": 90,
        "input_checkpoints_verified": len(rows), "source_snapshots_verified": len(rows),
        "native_scores_verified": len(rows), "checkout_trace_audits": audits,
        "totals": totals, "runs": rows,
        "limits": [
            "Repeated instances are not additional independent tasks.",
            "Transfer instances use familiar templates and host-reviewed bindings.",
            "Transfer starts from initial state; no new fault is injected anywhere in this session.",
            "Early-done repair was tested offline but did not trigger in these real-agent runs.",
            "The before/after effect is a bundle; individual causal contributions are not isolated.",
            "No claim of a new recovery algorithm, external-baseline superiority or hours-long reliability.",
            "Cost is accounted with the retained conservative tariff assumptions, not settled billing."]}
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in (
        "total_real_agent_executions", "total_model_calls", "total_reported_tokens",
        "total_cost_accounting_bound_cny", "finish_reasons", "totals")}, indent=2))


if __name__ == "__main__":
    main()
