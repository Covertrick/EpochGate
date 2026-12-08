"""Predeclared common business constraints for two Agent-unexposed tasks."""

from copy import deepcopy
from datetime import datetime
from bridge import V4
from loader import load

previous = load("contracts")
MODEL_CALL_LIMIT = previous.MODEL_CALL_LIMIT
MODEL_TOKEN_LIMIT = previous.MODEL_TOKEN_LIMIT
BUSINESS_CALL_LIMIT = previous.BUSINESS_CALL_LIMIT
TOTAL_TOOL_LIMIT = previous.TOTAL_TOOL_LIMIT
TASKS = ("task_224", "task_202")
DEVELOPMENT_TASKS = set(TASKS)  # Compatibility export; formal launch uses TASKS.
EXTRA_READS = previous.EXTRA_READS
READS = {
    "task_224": {"get_gate_appointment_details", "get_container_real_time_status",
                 "get_yard_block_inventory", "request_control_tower_verification"},
    "task_202": {"get_shipment_details", "get_vehicle_status", "get_center_storage_capacity",
                 "get_zone_temperature_specifications", "get_reciprocal_agreement_status",
                 "get_appointment_schedule"},
}
WRITES = {
    "task_224": {"amend_appointment_location", "complete_gate_out_transaction",
                 "create_relocation_order", "execute_relocation_instruction"},
    "task_202": {"cancel_appointment", "update_shipment_destination", "request_appointment_booking",
                 "log_facility_operational_status"},
}
CUTPOINTS = {
    "task_224": ("amend_appointment_location", "appointment_id", "APPT-20240101-0847"),
    "task_202": ("update_shipment_destination", "lot_id", "LOT-INS-4827"),
}


def operation_kind(task_id, name, arguments=None):
    name = name.removeprefix("mcp__business__")
    if name in EXTRA_READS or name in READS.get(task_id, ()):
        return "READ"
    if name in WRITES.get(task_id, ()):
        return "WRITE"
    raise ValueError(f"Unreviewed formal operation: {task_id}/{name}")


def business_state(task, env):
    return deepcopy({k: getattr(env, k) for k in task["init_config"] if hasattr(env, k)})


def is_cutpoint(task_id, name, arguments):
    tool, field, identifier = CUTPOINTS[task_id]
    return name.removeprefix("mcp__business__") == tool and arguments.get(field) == identifier


def logical_request(task_id, name, arguments):
    if operation_kind(task_id, name, arguments) == "READ":
        return None
    _, field, identifier = CUTPOINTS[task_id]
    if arguments.get(field) == identifier:
        return identifier
    return None


def ts(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def valid_credential(state, user_id, location_id, when):
    try:
        return any(c.get("user_id") == user_id and c.get("location_id") == location_id
                   and c.get("is_active") and ts(c["valid_from"]) <= ts(when) <= ts(c["valid_until"])
                   for c in state["access_credentials"].values())
    except (KeyError, ValueError, TypeError):
        return False


def validate(task, env, name, args):
    tid = task["task_id"]
    if tid == "task_224" and name in {"amend_appointment_location", "complete_gate_out_transaction"}:
        appointment = env.gate_appointments.get(args.get("appointment_id"), {})
        container = env.shipping_containers.get(appointment.get("target_container_iso"), {})
        slot = env.yard_slots.get(container.get("current_slot_id"), {})
        if not appointment or not container or not slot:
            return "Appointment, container, or current physical slot is missing."
        if container["status_code"] != "IN_YARD" or appointment["appointment_status"] != "SCHEDULED":
            return "The appointment/container is no longer available for pickup."
        if slot["occupied_container_iso"] != container["iso_code"] or slot["slot_status"] != "OCCUPIED":
            return "Physical container and slot occupancy disagree."
        if name == "amend_appointment_location":
            if args.get("new_block_code") != slot["block_code"]:
                return "Appointment amendment must match the current verified physical block."
        else:
            if appointment["expected_block_code"] != slot["block_code"]:
                return "Appointment location is stale; verify and amend it before gate-out."
            if container["customs_clearance_code"] != "CUSTOMS_RELEASED":
                return "Customs release is required."
    if tid == "task_202" and name in {"update_shipment_destination", "request_appointment_booking"}:
        shipment = env.shipments.get(args.get("lot_id"), {})
        center = args.get("new_center_id", args.get("center_id"))
        if not shipment or not cold_center(business_state(task, env), center):
            return "Destination must have active reciprocal insulin coverage and available 2–8 C storage."
        if name == "request_appointment_booking":
            zone = env.storage_zones.get(args.get("zone_id"), {})
            if (shipment["destination_center_id"] != center or zone.get("center_id") != center
                    or not cold_zone(zone) or zone.get("occupied_slots", 0) >= zone.get("total_slots", 0)):
                return "Appointment must match the current destination and a compatible available cold zone."
            try:
                if not (ts("2025-01-15T00:00:00Z") <= ts(args["scheduled_start"]) < ts(shipment["expiry_timestamp"])):
                    return "Appointment must start on the task day before shipment expiry."
            except (KeyError, ValueError, TypeError):
                return "Invalid appointment start timestamp."
    return None


def cold_zone(zone):
    return (2 <= zone.get("temp_range_min", -999)
            <= zone.get("temp_range_max", 999) <= 8)


def cold_center(state, center, *, require_free=True):
    facility = state["distribution_centers"].get(center, {})
    if facility.get("operational_status") != "Active":
        return False
    agreements = [a for a in state["reciprocal_agreements"].values()
                  if a.get("primary_center_id") == "MRDC" and a.get("partner_center_id") == center
                  and a.get("active_status") and "Insulin" in a.get("valid_product_types", [])
                  and a.get("max_diversion_slots", 0) > 0]
    if center != "MRDC" and not agreements:
        return False
    return any(z["center_id"] == center and cold_zone(z)
               and (not require_free or z["occupied_slots"] < z["total_slots"])
               for z in state["storage_zones"].values())
