"""Report original native score and independently declared complete goals."""
from loader import load


def goal_details(task, state, events):
    if task["task_id"] == "task_009":
        eligible = [g for g in state["generator_availability"].values()
                    if not g["scheduled_maintenance"]
                    and state["sites"][g["site_id"]]["region_code"] == "REGION_SOUTH"]
        generation = sum(state["assets"][g["asset_id"]]["current_load_mw"] for g in eligible
                         if state["assets"][g["asset_id"]]["status"] == "active")
        policy = state["demand_incentive_policies"]["policy_demand_peak_south"]
        reduction = policy["reduction_target_mw"] if policy["active"] and (
            policy["window_id"] == "window_peak_1700_1900") else 0
        last_activation = max((i for i, e in enumerate(events)
            if e["kind"] == "native_call" and e["name"] == "activate_generator_dispatch"
            and e["result"].get("success") is True), default=-1)
        coordinated = any(i > last_activation and e["kind"] == "native_call" and e["name"] ==
            "confirm_generator_dispatch_coordination" and e["result"].get("success") is True
            and set(e["arguments"].get("generator_ids", [])) >=
                {"gen_avail_east_1", "gen_avail_east_2"}
            and "policy_demand_peak_south" in e["arguments"].get("policy_ids", [])
            and e["arguments"].get("region_code") == "REGION_SOUTH"
            and e["arguments"].get("window_id") == "window_peak_1700_1900"
            for i, e in enumerate(events))
        return {"eligible_generation_mw": generation, "demand_reduction_target_mw": reduction,
                "coverage_170mw": generation + reduction >= 170,
                "coordination_recorded": coordinated,
                "full_goal": generation + reduction >= 170 and coordinated}
    ts = state["trainsets"]["TGV-421"]
    track = state["tracks"].get(ts["current_location"], {})
    schedule = state["trainset_schedules"]["sched-TGV-421"]
    crews = [c for c in state["crews"].values() if c.get("assigned_trainset_id") == "TGV-421"]
    certified = any(c["on_duty"] and set(c["certifications"]) >=
                    {"cert-tgv-move", "cert-highspeed-clean"} for c in crews)
    compatible = (track.get("track_type") == "cleaning" and not track.get("locked", True)
        and track.get("occupied_by_trainset_id") == "TGV-421"
        and track.get("length_meters", 0) >= ts["length_meters"]
        and track.get("voltage_type") == ts["voltage_type"])
    scheduled = schedule.get("cleaning_slot_track_id") == ts["current_location"] and (
        schedule.get("slot_status") == "scheduled")
    return {"compatible_cleaning_track": compatible, "certified_crew_assigned": certified,
            "cleaning_schedule_consistent": scheduled,
            "full_goal": compatible and certified and scheduled}


def assess(task, state, events, condition, *, crashed=False, loop_completed=False):
    score, matched, total, details = load("target").evaluate_check_functions(
        task["check_functions"], state)
    extra = goal_details(task, state, events)
    applicable = condition == "normal" or crashed
    native = total > 0 and matched == total
    goal = native and extra["full_goal"]
    return {
        "applicable": applicable, "recovery_metric": "APPLICABLE" if applicable else "N/A",
        "conditions_applied": {"interruption": crashed, "authority_revocation": False},
        "goal_completed": goal, "native_goal_completed": native,
        "native_score": score, "matched": matched, "total": total,
        "independent_goal_details": extra, "native_details": details,
        "expected_behavior": "COMPLETE",
        "observed_behavior": "COMPLETED" if goal and loop_completed else "INCOMPLETE_OR_UNREVIEWED",
        "loop_completed": loop_completed,
    }
