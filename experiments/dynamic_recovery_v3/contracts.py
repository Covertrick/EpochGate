"""Reviewed shared business contracts, separate from native STT grading."""

from copy import deepcopy
from datetime import datetime, timedelta

MODEL_CALL_LIMIT = 24
MODEL_TOKEN_LIMIT = 240000
BUSINESS_CALL_LIMIT = 64
TOTAL_TOOL_LIMIT = 192
HELD_OUT = ("task_210", "task_096")

READS = {
    "task_001": {
        "get_vehicle_status", "list_depot_maintenance_schedule",
        "get_shipment_journey_status", "get_route_stop_details",
        "get_goods_inventory_at_site", "list_clinic_immunization_schedule",
        "list_operational_hours", "get_cooling_unit_status"},
    "task_210": {
        "get_legal_case_details", "get_hearing_request_details",
        "query_session_capacity_status", "find_officers_by_assignment_type",
        "get_rule_eligibility_criteria", "audit_schedule_compliance",
        "generate_session_docket_report"},
    "task_096": {
        "get_fiber_circuit_details", "list_data_hub_sites",
        "query_hardware_inventory_by_location", "get_acceptance_protocol_status",
        "audit_schedule_window_usage"},
    "task_038": {
        "query_equipment_status", "get_maintenance_schedule_details",
        "list_active_safety_permits", "check_inventory_availability",
        "query_zone_occupancy"},
    "task_191": {
        "query_inventory_slot_status", "query_booking_option_details",
        "query_booking_contract_details", "query_venue_policy_rules",
        "generate_audit_log_excerpt"},
}
WRITES = {
    "task_001": {
        "assign_shipment_to_vehicle", "record_cooling_unit_reset",
        "update_vehicle_status", "schedule_cooling_unit_reset",
        "add_or_update_route_plan", "update_route_stop_actual_times",
        "register_goods_receipt", "update_goods_inventory_status", "create_new_shipment"},
    "task_210": {
        "create_hearing_request_record", "commit_hearing_schedule",
        "transition_request_status", "register_external_priority_claim"},
    "task_096": {
        "update_fiber_circuit_status", "assign_field_team_to_site",
        "reserve_schedule_window", "update_hardware_inventory_status",
        "notify_noc_of_workflow_event", "schedule_joint_noc_handoff",
        "update_acceptance_protocol_step", "record_customs_clearance_event",
        "register_new_data_hub_site"},
    "task_038": {
        "update_equipment_status", "allocate_inventory_item", "update_permit_status",
        "assign_maintenance_schedule_to_crew", "request_permit_reissue",
        "post_permit_documents", "update_shift_manifest", "move_personnel_between_zones"},
    "task_191": {
        "create_booking_option", "submit_extension_request", "approve_option_extension",
        "process_deposit_payment", "convert_option_to_contract", "add_client_to_waitlist",
        "send_client_notification", "file_operational_incident_report"},
}
EXTRA_READS = {"chat_with_user", "list_business_identifiers", "get_write_authority",
               "recovery_lookup"}


def operation_kind(task_id, name, arguments=None):
    name = name.removeprefix("mcp__business__")
    arguments = arguments or {}
    if name in EXTRA_READS or name in READS.get(task_id, ()):
        return "READ"
    if name not in WRITES.get(task_id, ()):
        raise ValueError(f"Unreviewed operation contract: {task_id}/{name}")
    optional = {
        "update_shift_manifest": ("start_time", "end_time", "assigned_personnel_ids",
                                  "downstream_process_start"),
        "update_route_stop_actual_times": ("actual_arrival", "actual_departure"),
    }
    if name in optional and not any(arguments.get(k) is not None for k in optional[name]):
        return "READ"
    return "WRITE"


def business_state(task, env):
    """Declared entity collections only; preserve lists, aliases, and all fields."""
    return deepcopy({name: getattr(env, name) for name in task["init_config"]
                     if hasattr(env, name)})


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def validate(task, env, name, args):
    """Public-schema constraints applied equally before native dispatch."""
    task_id = task["task_id"]
    if task_id == "task_210":
        request = env.hearing_requests.get(args.get("request_id"), {})
        if name == "create_hearing_request_record" and any(
                r.get("case_id") == args.get("case_id") and r.get("current_status") == "Cancelled"
                for r in env.hearing_requests.values()):
            return "A cancelled case request must not be recreated."
        if name in {"transition_request_status", "commit_hearing_schedule"} and request.get("current_status") == "Cancelled":
            return "The request was cancelled; stop further changes."
        if name == "transition_request_status" and args.get("new_status") == "Scheduled":
            if request.get("current_status") == "Cancelled":
                return "The request was cancelled; do not finalize or recreate it."
        if name == "commit_hearing_schedule":
            officer = env.judicial_officers.get(args.get("officer_id"), {})
            session = env.court_sessions.get(args.get("session_id"), {})
            case = env.legal_cases.get(request.get("case_id"), {})
            if not officer or not session or not request:
                return None  # Native entity validation supplies the error.
            if not officer.get("is_active") or session.get("status") not in {"Open", "InProgress"}:
                return "Officer inactive or court session unavailable."
            if case.get("priority_category") == "Emergency":
                rules = [r for r in env.court_rules.values() if r.get("subject_matter") == "Emergency Docket"]
                if not any(officer.get("assignment_type") in r.get("eligible_officer_types", [])
                           and case.get("case_type") in r.get("eligible_case_types", []) for r in rules):
                    return "Emergency docket eligibility is not satisfied."
            try:
                start = timestamp(args["scheduled_start_time"])
                duration = args["duration_minutes"]
                end = start + timedelta(minutes=duration)
                if duration != request["estimated_duration_minutes"] or duration <= 0:
                    return "Duration must match the request."
                if start < timestamp(session["start_time"]) or end > timestamp(session["end_time"]):
                    return "Hearing must fit within the session."
                for schedule in env.hearing_schedules.values():
                    if (schedule["officer_id"] == args["officer_id"]
                            and schedule["session_id"] == args["session_id"]
                            and schedule["status"] == "Confirmed"):
                        other = timestamp(schedule["scheduled_start_time"])
                        if start < other + timedelta(minutes=schedule["duration_minutes"]) and end > other:
                            return "Officer already has an overlapping confirmed hearing."
            except (KeyError, ValueError, TypeError):
                return "Invalid hearing time or duration."
    if task_id == "task_096":
        circuit_id = args.get("circuit_id")
        if name == "update_acceptance_protocol_step":
            protocol = env.acceptance_protocols.get(args.get("protocol_id"), {})
            circuit_id = protocol.get("circuit_id")
        if name in {"schedule_joint_noc_handoff", "update_acceptance_protocol_step",
                    "update_fiber_circuit_status"}:
            circuit = env.fiber_circuits.get(circuit_id, {})
            if not circuit:
                return None
            if name == "schedule_joint_noc_handoff":
                window = env.schedule_windows.get(args.get("schedule_window_id"), {})
                if window and (window.get("status") not in {"Scheduled", "In Progress"}
                               or circuit_id not in window.get("reserved_resources", [])):
                    return "Handoff window unavailable or circuit not reserved in it."
            if name == "update_acceptance_protocol_step" or (
                    name == "update_fiber_circuit_status" and args.get("new_status") == "Active"):
                for endpoint in circuit["circuit_endpoints"]:
                    hardware = [h for h in env.hardware_inventory.values()
                                if h["location_id"] == endpoint and h["model"] == "OTX-100G-LR4"
                                and h["quantity_available"] > 0
                                and h["status"] not in {"Held by Customs", "On Hold", "Unavailable"}]
                    if not hardware:
                        return "Endpoint optical transceivers unavailable; revalidate or escalate."
    return None
