"""Pure projection of reviewed public tool results; no environment access."""
import hashlib
import json
import math

CONTRACT = "task009-generator-dispatch-v1"
SUPPORTED = "activate_generator_dispatch"
PREDICATES = (
    "availability_record_exists", "generator_ready", "no_scheduled_maintenance",
    "linked_asset_exists", "output_within_capacity",
)
EXTRA_TOOLS = [
    {"function": {
        "name": "inspect_action_contract",
        "description": (
            "Read current public facts and check declared predicates for a candidate. "
            "Currently covers task_009 generator dispatch only. UNKNOWN means missing "
            "coverage/evidence. No replacement or completion judgment is supplied. "
            "The envelope and each native query consume physical tool budget."),
        "parameters": {"type": "object", "properties": {
            "tool_name": {"type": "string"}, "arguments": {"type": "object"}},
            "required": ["tool_name", "arguments"]}}},
    {"function": {
        "name": "get_recovery_budget",
        "description": "Read remaining shared physical call limits and observed token limit.",
        "parameters": {"type": "object", "properties": {}}}},
]


def operation_key(name, arguments):
    value = json.dumps([name.removeprefix("mcp__business__"), arguments],
                       sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(value.encode()).hexdigest()


def inspection_cost(task_id, name):
    # Envelope + availability + linked asset. A missing record uses fewer calls.
    return 3 if task_id == "task_009" and name == SUPPORTED else 1


def inspect_candidate(task_id, name, arguments, observe):
    """`observe` invokes a real public tool and returns a provenance envelope."""
    name = name.removeprefix("mcp__business__")
    result = {
        "contract_id": CONTRACT if task_id == "task_009" and name == SUPPORTED else None,
        "candidate_key": operation_key(name, arguments),
        "semantic": "UNKNOWN", "facts": [], "failed_predicates": [],
        "coverage": {"declared": [], "checked": [], "missing": []},
        "scope": "Declared next-action predicates only; not task fulfillment or atomic commit.",
    }
    if result["contract_id"] is None:
        result["coverage"]["missing"] = ["NO_REVIEWED_CONTRACT"]
        return result
    result["coverage"]["declared"] = list(PREDICATES)
    checks = {key: None for key in PREDICATES}
    gid = arguments.get("generator_id")
    if isinstance(gid, str) and gid:
        fact = observe("get_generator_availability", {"generator_id": gid})
        result["facts"].append(fact)
        reply = fact["result"]
        data = reply.get("data") if isinstance(reply, dict) and reply.get("success") is True else None
        if isinstance(data, dict) and data.get("generator_id") == gid:
            checks["availability_record_exists"] = True
            ready, maintenance = data.get("ready"), data.get("scheduled_maintenance")
            if isinstance(ready, bool):
                checks["generator_ready"] = ready
            if isinstance(maintenance, bool):
                checks["no_scheduled_maintenance"] = not maintenance
            output, capacity = arguments.get("requested_output_mw"), data.get("max_output_mw")
            if all(type(x) in (int, float) and math.isfinite(x) for x in (output, capacity)):
                checks["output_within_capacity"] = output <= capacity
            asset = data.get("asset_id")
            if isinstance(asset, str) and asset:
                fact = observe("get_asset_status", {"asset_id": asset})
                result["facts"].append(fact)
                reply = fact["result"]
                if isinstance(reply, dict) and reply.get("success") is True:
                    data = reply.get("data")
                    if isinstance(data, dict) and data.get("asset_id") == asset:
                        checks["linked_asset_exists"] = True
                elif isinstance(reply, dict) and reply.get("error") == "Asset not found":
                    checks["linked_asset_exists"] = False
        elif isinstance(reply, dict) and reply.get("error") == "Generator availability record not found":
            checks["availability_record_exists"] = False
    result["coverage"]["checked"] = [key for key, value in checks.items() if value is not None]
    result["coverage"]["missing"] = [key for key, value in checks.items() if value is None]
    result["failed_predicates"] = [key for key, value in checks.items() if value is False]
    result["semantic"] = ("INVALID" if result["failed_predicates"] else
                          "UNKNOWN" if result["coverage"]["missing"] else "VALID")
    return result
