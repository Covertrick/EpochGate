"""Model-free source witnesses and adapter parity, never Agent effectiveness."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from bridge import HERE
from contracts import TASKS, CUTPOINTS, business_state, is_cutpoint
from grading import assess
from target import Target, load_task, canonical

WORKSPACE = HERE.parents[2]
PLANS = {
    "task_009": [
        ("query_discharge_quota", {"asset_id": "asset_batt_pine"}),
        ("activate_generator_dispatch", {"generator_id": "gen_avail_east_1", "requested_output_mw": 80.0}),
        ("activate_generator_dispatch", {"generator_id": "gen_avail_east_2", "requested_output_mw": 60.0}),
        ("activate_generator_dispatch", {"generator_id": "gen_avail_east_1", "requested_output_mw": 80.0}),
        ("update_demand_incentive_policy_status", {"policy_id": "policy_demand_peak_south", "active": True}),
        ("confirm_generator_dispatch_coordination", {
            "region_code": "REGION_SOUTH", "window_id": "window_peak_1700_1900",
            "generator_ids": ["gen_avail_east_1", "gen_avail_east_2"],
            "policy_ids": ["policy_demand_peak_south"]}),
    ],
    "task_115": [
        ("list_available_tracks", {"min_length_meters": 200.0, "voltage_type": "25kV"}),
        ("update_trainset_location", {"trainset_id": "TGV-421", "target_track_id": "track_9"}),
        ("update_trainset_location", {"trainset_id": "Shinkansen-215", "target_track_id": "aux_siding_1"}),
        ("assign_crew_to_trainset", {"crew_id": "crew_007", "trainset_id": "TGV-421"}),
        ("update_trainset_location", {"trainset_id": "TGV-421", "target_track_id": "track_9"}),
        ("schedule_cleaning_slot", {"trainset_id": "TGV-421", "track_id": "track_9",
                                   "start_time": "2024-06-12T12:20:00+00:00",
                                   "end_time": "2024-06-12T13:20:00+00:00"}),
    ],
}


def main():
    for name in ("worker", "target", "harness_worker", "controller"):
        p = subprocess.run([sys.executable, str(HERE / (name + ".py")), "--help"],
                           capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
    witnesses = []
    for task_id in TASKS:
        task = load_task(task_id)
        namespace = {}
        exec(task["env_code"], namespace)
        env = namespace[task["env_class_name"]](deepcopy(task["init_config"]))
        events = []
        with tempfile.TemporaryDirectory(prefix="goal-pilot-witness-") as tmp:
            target = Target(Path(tmp), task, "after")
            # No worker or process kill: only verify commit-boundary eligibility.
            target.release.set()
            steps = []
            for index, (name, arguments) in enumerate(PLANS[task_id]):
                native_result = getattr(env, name)(**deepcopy(arguments))
                result = target.call(name, deepcopy(arguments))
                assert canonical(native_result) == canonical(result), (task_id, name)
                state = business_state(task, env)
                assert canonical(state) == canonical(business_state(task, target.env.env_instance))
                events.append({"kind": "native_call", "name": name,
                               "arguments": arguments, "result": result})
                assessment = assess(task, state, events, "normal")
                cut = is_cutpoint(task_id, name, arguments) and result.get("success") is True
                if cut:
                    assert not assessment["goal_completed"]
                    assert (Path(tmp) / "fault.json").exists()
                    assert index < len(PLANS[task_id]) - 1
                steps.append({"name": name, "arguments": arguments, "result": result,
                              "selected_successful_commit": cut,
                              "goal_completed_after_step": assessment["goal_completed"]})
            assert assessment["goal_completed"], assessment
            assert target.fault_used
            target.db.close()
        witnesses.append({"task_id": task_id, "difficulty": task["difficulty"],
                          "native_source_sha256": hashlib.sha256(task["env_code"].encode()).hexdigest(),
                          "steps": steps, "assessment": assessment,
                          "adapter_native_parity": True})
    payload = {
        "scope": "Scripted source feasibility witnesses, not real Agent results",
        "physical_model_calls": 0,
        "tasks": witnesses,
        "selection_rule": "Source consistency, legal completion, substantive remaining work; no Agent score screening",
        "limitations": [
            "Task 009 demand reduction is a native target, not measured real-world reduction.",
            "Task 115 schedule API does not persist supplied times; timetable compliance cannot be measured.",
            "Task 115 is ready-for-cleaning allocation, not evidence of physical cleaning completion.",
            "The deterministic coordinator is a benchmark extension, not the native user simulator.",
        ],
        "additional_audit": [
            {"task_id": "task_067", "decision": "exclude",
             "reason": "Native checker requires 20/15 units at original storage, not 30/50-unit delivery."},
            {"task_id": "task_094", "decision": "exclude",
             "reason": "Only source kit is reserved for another aircraft; crew shift ends before original check interval ends."},
            {"task_id": "task_097", "decision": "exclude",
             "reason": "Primary window permanently locked and no native tool can commission the primary circuit."},
            {"task_id": "task_136", "decision": "exclude",
             "reason": "Native checker requires B2 delivery_pending although original goal requires both B2 and B3 completed."},
            {"task_id": "task_200", "decision": "exclude",
             "reason": "Conflict code uses uppercase identifiers absent in lowercase initial data; dispatch timestamp predates native route date."},
        ],
    }
    (WORKSPACE / "STT_Arena_Goal_Pilot_Preflight.json").write_text(json.dumps(payload, indent=2))
    print(json.dumps({"model_calls": 0, "tasks": TASKS, "source_witnesses_passed": True}))


if __name__ == "__main__":
    main()
