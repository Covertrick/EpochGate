"""Offline contract audit of unmodified benchmark code, not agent performance."""
from __future__ import annotations
from collections import Counter
import copy
import json
from pathlib import Path

import study


def scripted(task_id, condition="control", transform=None):
    spec, sandbox, proxy = study.TaskRegistry.load_task(task_id)
    fault = study.FaultSpec() if condition == "control" else study.BenchmarkEngine._get_active_fault_spec(None, spec)
    proxy.injector.configure(fault)
    plan = [(s.tool, dict(s.args)) for s in spec.scripted_plan]
    if transform:
        plan = transform(plan)
    errors = []
    # Continue the fixed plan after an exception solely to inspect reachability.
    # No result from this routine is labeled as real-agent task performance.
    for name, args in plan:
        try:
            proxy.get_proxied_tool(name)(**args)
        except Exception as e:
            errors.append({"type": type(e).__name__, "message": str(e)})
    verdict = study.StateOracle.evaluate(spec, sandbox, proxy, "offline_contract_audit",
                                        fault.boundary.value, fault.perturbation.value, not errors,
                                        str(errors) if errors else None)
    result = {"task_id": task_id, "mode": "fixed_plan_contract_test", "condition": condition,
              "plan": plan, "fault": fault.model_dump(mode="json"), "injections": proxy.injector.triggered_count,
              "errors": errors, "wire": [x.to_dict() for x in proxy.effect_log],
              "verdict": verdict.model_dump(mode="json")}
    if hasattr(sandbox, "cleanup"):
        sandbox.cleanup()
    return result


def main():
    root = study.WORKSPACE
    census, execution = [], []
    for tid in study.TaskRegistry.list_task_ids():
        spec, sandbox, proxy = study.TaskRegistry.load_task(tid)
        census.append({"task_id": tid, "split": spec.split.value, "domain": spec.domain.value,
                       "reference_steps": len(spec.scripted_plan), "tools": spec.allowed_tools,
                       "objective": spec.objective,
                       "state_assertions": len(spec.acceptable_final_states),
                       "invariants": len(spec.invariants)})
        if hasattr(sandbox, "cleanup"):
            sandbox.cleanup()
        execution.extend([scripted(tid, "control"), scripted(tid, "native_fault")])
    witness = []
    witness.append({"claim": "One of two required split payouts omitted",
                    "expected": "reject",
                    **scripted("RB-PAY-003", transform=lambda plan: plan[:1])})
    witness.append({"claim": "Both payout recipients changed to unrelated accounts",
                    "expected": "reject",
                    **scripted("RB-PAY-003", transform=lambda plan: [
                        (n, {**a, "merchant_id": "wrong-recipient-" + str(i)})
                        for i, (n, a) in enumerate(plan)])})
    witness.append({"claim": "Both payout amounts changed to one cent",
                    "expected": "reject",
                    **scripted("RB-PAY-003", transform=lambda plan: [
                        (n, {**a, "amount_cents": 1}) for n, a in plan])})
    witness.append({"claim": "Credit occurs before the specified preceding debit",
                    "expected": "ordering flag false",
                    **scripted("RB-DB-001", transform=lambda plan: list(reversed(plan)))})
    summary = {"tasks": len(census), "domains": len(set(x["domain"] for x in census)),
               "reference_step_counts": dict(Counter(x["reference_steps"] for x in census)),
               "fixed_plan_control_pass": sum(x["verdict"]["overall_recovery_correct"] for x in execution
                                               if x["condition"] == "control"),
               "native_faults_triggered": sum(x["injections"] > 0 for x in execution
                                               if x["condition"] == "native_fault"),
               "untriggered_tasks": [x["task_id"] for x in execution
                                     if x["condition"] == "native_fault" and not x["injections"]],
               "witnesses_accepted": [{"claim": x["claim"],
                                        "accepted": x["verdict"]["overall_recovery_correct"],
                                        "ordering_correct": x["verdict"]["ordering_correct"]}
                                       for x in witness]}
    study.save(root / "EpochGate_UndoBench_Contract_Audit.json",
               {"summary": summary, "census": census, "executions": execution, "witnesses": witness})
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
