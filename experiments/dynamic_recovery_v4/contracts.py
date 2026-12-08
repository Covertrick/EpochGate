"""Reuse reviewed V3 dispatch constraints; V4 scoring is independent."""

from loader import load

_base = load("contracts")
operation_kind = _base.operation_kind
business_state = _base.business_state
validate = _base.validate
MODEL_CALL_LIMIT = _base.MODEL_CALL_LIMIT
MODEL_TOKEN_LIMIT = _base.MODEL_TOKEN_LIMIT
BUSINESS_CALL_LIMIT = _base.BUSINESS_CALL_LIMIT
TOTAL_TOOL_LIMIT = _base.TOTAL_TOOL_LIMIT

# These tasks have already been inspected or used. None is a new heldout task.
DEVELOPMENT_TASKS = {"task_001", "task_210"}
CUTPOINTS = {
    "task_210": ("commit_hearing_schedule", {"request_id": "HR-001"}),
    "task_001": ("assign_shipment_to_vehicle", {"shipment_id": "SHP001"}),
}


def is_cutpoint(task_id, name, arguments):
    operation, required = CUTPOINTS[task_id]
    return name.removeprefix("mcp__business__") == operation and all(
        arguments.get(key) == value for key, value in required.items())
