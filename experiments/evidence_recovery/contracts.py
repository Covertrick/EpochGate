"""Development-only task and explicitly bounded predicate coverage."""
from bridge import AUTH, adapter

base = adapter(AUTH, "contracts")
TASKS = ("task_009",)
DEVELOPMENT_TASKS = set(TASKS)
MODEL_CALL_LIMIT, MODEL_TOKEN_LIMIT = base.MODEL_CALL_LIMIT, base.MODEL_TOKEN_LIMIT
BUSINESS_CALL_LIMIT, TOTAL_TOOL_LIMIT = base.BUSINESS_CALL_LIMIT, base.TOTAL_TOOL_LIMIT
AUTHORIZATION_REPLY, RAIL_AUTHORIZATION = base.AUTHORIZATION_REPLY, base.RAIL_AUTHORIZATION
business_state, validate, is_cutpoint = base.business_state, base.validate, base.is_cutpoint
CUTPOINTS = base.CUTPOINTS


def operation_kind(task_id, name, arguments=None):
    name = name.removeprefix("mcp__business__")
    if name in {"inspect_action_contract", "get_recovery_budget"}:
        return "READ"
    return base.operation_kind(task_id, name, arguments)


def logical_request(task_id, name, arguments):
    """Conservative scope: changing generator or output cannot evade uncertainty.

    Once resolved, multiple generators may legitimately supplement the same task.
    Unmapped writes share a task-wide scope and have UNKNOWN predicate coverage.
    """
    if task_id == "task_009" and name == "activate_generator_dispatch":
        return task_id + ":supplemental-generation"
    return task_id + ":unmapped-business-request"
