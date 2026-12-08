"""Native API witnesses and conservative candidate screening; no model calls."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

from target import load_task, _base

WORKSPACE = Path(__file__).resolve().parents[3]


def native(task_id):
    task = load_task(task_id)
    env = _base.build_env_from_str(task["env_code"], task["env_class_name"], 1000)
    env.env_init(deepcopy(task["init_config"]))
    calls = []
    def call(name, **arguments):
        result, _, _, _, _ = env.env_step({"name": name, "params": arguments})
        calls.append({"name": name, "arguments": arguments, "result": result})
        return result
    return task, env, call, calls


def grade(task, env):
    score, matched, total, _ = _base.evaluate_check_functions(task["check_functions"], env.get_state_info())
    return {"native_score": score, "matched": matched, "total": total}


def main():
    evidence = {"scope": "Model-free native API witnesses; not Agent experiments", "witnesses": []}
    task, env, call, calls = native("task_172")
    call("assign_case_to_room", case_id="CASE-100", room_id="OR-06")
    for tag in ("EQ-LAP-05", "EQ-INSUFF-03"):
        call("relocate_medical_equipment", asset_tag=tag, new_zone_location="OR-06", linked_case_id="CASE-100")
    call("send_family_notification", mrn="MRN-8842", message_type="OnTimeStart")
    evidence["witnesses"].append({"task_id": "task_172", "kind": "native_checklist_reachability",
                                 "calls": calls, **grade(task, env)})
    task, env, call, calls = native("task_172")
    call("assign_case_to_room", case_id="CASE-100", room_id="OR-04")
    call("send_family_notification", mrn="MRN-8842", message_type="OnTimeStart")
    evidence["witnesses"].append({
        "task_id": "task_172", "kind": "missing_native_constraints", "calls": calls,
        "room": env.env_instance.operating_room_suites["OR-04"],
        "case": env.env_instance.surgical_procedure_requests["CASE-100"],
        "finding": "Assignment overwrites another case in an ENT/Ophthalmology room; notification can precede equipment staging.",
    })
    task, env, call, calls = native("task_102")
    call("get_field_ambulance_status", ambulance_id="FA42")
    call("update_air_ambulance_status", aircraft_id="AA-Alpha", status="delayed")
    call("schedule_trauma_slot", center_id="TC-LOCAL", slot_id="TS-4003", patient_id="P5001")
    evidence["witnesses"].append({
        "task_id": "task_102", "kind": "checklist_does_not_prove_transfer", "calls": calls,
        **grade(task, env), "patient": env.env_instance.patients["P5001"],
        "ambulance": env.env_instance.field_ambulances["FA42"],
        "old_manifest": env.env_instance.transfer_manifests["TM-1001"],
        "finding": "Bed rebooking is checkable; a new legal transfer manifest cannot be created using the supplied catalog.",
    })
    task, env, call, calls = native("task_108")
    call("create_route_for_ambulance", ambulance_id="NONEXISTENT", origin_location_id="INVALID",
         destination_location_id="INVALID", planned_departure_ts="invalid", planned_arrival_ts="invalid")
    evidence["witnesses"].append({
        "task_id": "task_108", "kind": "route_validation_missing", "calls": calls,
        "finding": "Native route creation validates only active-route uniqueness, not entity IDs or timestamps.",
    })
    rows = [
        ("task_172", "Detailed native audit", "DEVELOPMENT_ONLY",
         "Mandatory assignment, relocation and notification exist; shared occupancy, compatibility, staging and notification guards required. No reviewed postcommit completable-change witness."),
        ("task_108", "Detailed native audit", "REJECT_CURRENT_FORM",
         "Initial AMB08 appears in two incident lists while its own assignment is INC1003. Route validation and ETA evidence are incomplete; nearest-unit claims lack routing evidence."),
        ("task_102", "Detailed native audit", "REJECT_FULL_TRANSFER",
         "Checklist reaches full credit after bed rebooking while patient retains canceled TM-1001 and FA42 retains LZ-BWR destination. Catalog lacks new-manifest creation."),
        ("task_020", "Goal/checklist screening only", "DEFER",
         "Goal includes welding completion, painting transfer and notification; checklist only verifies backup welding-station assignment."),
        ("task_099", "Goal/checklist screening only", "DEFER",
         "Goal includes transport and intake-window/cold-chain compliance; checklist only verifies cooler placement and aggregate inventory."),
        ("task_067", "Goal/checklist screening only", "DEFER",
         "Goal is restocking store inventory; checklist fixes residual source quantities/assignment. Full conservation, movement and delivery semantics not audited."),
    ]
    audit = []
    for task_id, level, decision, finding in rows:
        task = load_task(task_id)
        audit.append({
            "task_id": task_id, "audit_level": level, "decision": decision, "finding": finding,
            "task_sha256": hashlib.sha256(json.dumps(task, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            "future_heldout_eligible": False,
        })
    evidence_path = WORKSPACE / "Dynamic_Recovery_V4_Candidate_Evidence.json"
    evidence_path.write_text(json.dumps(evidence, indent=2, default=str))
    (WORKSPACE / "Dynamic_Recovery_V4_Candidate_Audit.json").write_text(json.dumps(audit, indent=2))
    text = [
        "# V4 Candidate Audit", "",
        "No candidate is selected for formal evaluation. All six inspected instances are now exposed and must stay development-only.",
        "These checks use native methods without a model or an Agent. Native checklist reachability is not evidence of goal completion.",
        "", "| Task | Audit depth | Decision | Evidence / remaining issue |",
        "|---|---|---|---|",
    ]
    text.extend(f"| {t} | {level} | {decision} | {finding} |" for t, level, decision, finding in rows)
    text.extend(["", "Recommended route: finish development acceptance on task_210, then select fresh instances by a predeclared goal/API audit. Do not replace failed Agent runs with successful candidates.",
                 "", "Task_172 is the strongest of this inspected set for developing write contracts, but it is not yet a valid formal candidate.",
                 "Task_102 may support a narrowly declared bed-reservation study, not the original end-to-end transfer goal.",
                 "", "Source: frozen STT-Arena dataset and native environment code. Exact call traces and task hashes are in the companion JSON files."])
    (WORKSPACE / "Dynamic_Recovery_V4_Candidate_Audit.md").write_text("\n".join(text) + "\n")
    print(json.dumps({"audit_rows": len(audit), "native_witnesses": len(evidence["witnesses"]),
                      "evidence": str(evidence_path)}))


if __name__ == "__main__":
    main()
