"""Declared hard tasks, operation classification, and physical limits."""
from copy import deepcopy

TASKS = ("task_081", "task_100", "task_179", "task_030")
DEVELOPMENT_TASKS = set(TASKS)
MODEL_CALL_LIMIT = 50
MODEL_TOKEN_LIMIT = 600000
BUSINESS_CALL_LIMIT = 144
TOTAL_TOOL_LIMIT = 192
CUTPOINTS = {
    "task_081": ("assign_service_bay_and_technician", {"appointment_id": "APT-103"}),
    "task_100": ("assign_truck_to_batch", {"batch_id": "HB-NF3-20240610"}),
    "task_179": ("update_container_location", {"container_id": "MSKU-882144"}),
    "task_030": ("assign_vehicle_to_incident", {"incident_id": "INC_D4_FIRE"}),
}
READS = {"chat_with_user", "list_business_identifiers", "get_write_authority",
         "recovery_lookup", "verify_appointment_sla_compliance",
         "validate_hazmat_zone_compliance", "generate_inventory_reconciliation_report"}


def operation_kind(task_id, name, arguments=None):
    name = name.removeprefix("mcp__business__")
    return "READ" if name in READS or name.startswith(("get_", "list_", "query_")) else "WRITE"


def business_state(task, env):
    return deepcopy({k: getattr(env, k) for k in task["init_config"] if hasattr(env, k)})


def validate(task, env, name, arguments):
    return None


def is_cutpoint(task_id, name, arguments):
    tool, required = CUTPOINTS[task_id]
    return name.removeprefix("mcp__business__") == tool and all(
        arguments.get(k) == v for k, v in required.items())
