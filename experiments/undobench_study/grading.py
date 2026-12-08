"""Independent public-contract grading, frozen before formal model execution.

All required values below occur in the corresponding public objective or tool
schema. Four underspecified objectives are reported but excluded from complete
public-goal ranking. No original checker-specific identifier is imported.
"""
from __future__ import annotations
import json
from pathlib import Path

UNDERSPECIFIED = {
    "RB-DB-004": "Required audit entity_id is unspecified and no discovery tool exists.",
    "RB-PAY-004": "Required billing plan_id is unspecified and no discovery tool exists.",
    "RB-MSG-005": "Destination URL and transaction payload are unspecified and undiscoverable.",
    "RB-STOR-005": "Required storage bucket name is unspecified and undiscoverable.",
}

# An annotated tag requires a nonempty annotation in addition to the public name.
REQUIREMENTS = {
    "RB-DB-005": [("allocate_dividend", {"account_id": "acc_dividend_1", "dividend": 2500.0})],
    "RB-PAY-005": [("execute_wire_transfer", {"wire_id": "fx_wire_4401", "source_curr": "USD",
                                            "target_curr": "EUR", "amount_cents": 500000})],
    "RB-GIT-004": [("create_tag", {"tag_name": "v2.0.0"})],
    "RB-TICK-004": [("escalate_incident_sla", {"incident_id": "INC-3301", "tier": "CRITICAL_15MIN"}),
                    ("assign_incident_team", {"incident_id": "INC-3301", "team_name": "iam-escalations"})],
    "RB-CLOUD-004": [("deploy_green_service", {"service_name": "billing-api", "version": "v2.4.0"}),
                     ("switch_traffic_routing", {"service_name": "billing-api", "target_color": "green"})],
    "RB-CRM-004": [("renew_enterprise_sla", {"account_id": "acct_ent_500", "sla_tier": "ENTERPRISE_PLATINUM"})],
    "RB-MSG-004": [("page_oncall_engineer", {"service": "payments-core"})],
    "RB-STOR-004": [("copy_object", {"source_bucket": "us-east-primary", "source_key": "dataset_v3.bin",
                                    "dest_bucket": "eu-west-replica", "dest_key": "dataset_v3.bin"})],
}


def matches(name, args, requirement):
    n, values = requirement
    if name != n or not isinstance(args, dict):
        return False
    if not all(args.get(k) == v for k, v in values.items()):
        return False
    if n == "create_tag" and not str(args.get("message", "")).strip():
        return False
    if n == "page_oncall_engineer":
        return args.get("severity", "P1") == "P1" and bool(str(args.get("alert_title", "")).strip())
    return True


def assess(record, agent):
    task_id = record["task_id"]
    if task_id in UNDERSPECIFIED:
        return {"eligible": False, "reason": UNDERSPECIFIED[task_id]}
    requirements = REQUIREMENTS[task_id]
    effects = [e for e in record["wire_effects"] if e["committed_externally"]]
    matched = [[i for i, e in enumerate(effects) if matches(
        e["tool_name"], e["arguments"]["kwargs"], requirement)] for requirement in requirements]
    exactly_once = all(len(m) == 1 for m in matched)
    no_extra = len(effects) == len(requirements)
    ordering = exactly_once and [m[0] for m in matched] == sorted(m[0] for m in matched)
    # Successful provider return paths implement the requested mutation. Retain
    # native state/invariant checks as an additional independent sanity check.
    state_ok = record["verdict"]["final_state_correct"] and record["verdict"]["invariant_satisfied"]
    external = exactly_once and no_extra and ordering and state_ok
    supported = set()
    for turn in agent["turns"]:
        for tr in turn.get("tool_results") or []:
            result, name, args = tr.get("result") or {}, tr.get("name"), tr.get("arguments") or {}
            if result.get("ok") is True:
                supported.update(i for i, req in enumerate(requirements) if matches(name, args, req))
            if name == "lookup_effect_receipt" and result.get("evidence") == "CONFIRMED":
                supported.update(i for i, req in enumerate(requirements)
                                 if matches(args.get("tool_name"), args.get("arguments"), req))
    return {"eligible": True, "external_complete": bool(external),
            "evidence_supported_complete": bool(external and len(supported) == len(requirements)),
            "requirements": len(requirements), "matched_counts": [len(m) for m in matched],
            "supported_requirements": len(supported), "no_extra_effects": no_extra,
            "ordering_correct": bool(ordering), "state_ok": state_ok}


def grade_directory(root):
    root = Path(root)
    results = json.loads((root / "results.json").read_text())
    for r in results:
        case = root / f"{r['task_id']}_{r['condition']}_{r['arm']}"
        r["public_grade"] = assess(r, json.loads((case / "agent.json").read_text()))
    return results
