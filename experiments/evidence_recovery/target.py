"""Common counted public inspections; all native business guards remain active."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from bridge import AUTH, adapter
from contracts import BUSINESS_CALL_LIMIT, TOTAL_TOOL_LIMIT, MODEL_CALL_LIMIT, MODEL_TOKEN_LIMIT
from evidence import inspect_candidate, operation_key

base = adapter(AUTH, "target")
load_task, rpc = base.load_task, base.rpc
DATA, canonical, is_read, effect_key = base.DATA, base.canonical, base.is_read, base.effect_key
_base = base._base


class Target(base.Target):
    def budget_snapshot(self):
        """Same counters as the common target/gateway, not process-local usage."""
        calls = self.db.execute("SELECT count(*) FROM events WHERE kind='api_attempt'").fetchone()[0]
        tokens = sum(json.loads(row[0]).get("total_tokens", 0) for row in
                     self.db.execute("SELECT body FROM events WHERE kind='api_usage'"))
        return {
            "tools": max(0, min(BUSINESS_CALL_LIMIT - self.tool_calls,
                                TOTAL_TOOL_LIMIT - self.total_tool_calls)),
            "business_calls": max(0, BUSINESS_CALL_LIMIT - self.tool_calls),
            "total_calls": max(0, TOTAL_TOOL_LIMIT - self.total_tool_calls),
            "replans": max(0, MODEL_CALL_LIMIT - calls),
            "tokens": max(0, MODEL_TOKEN_LIMIT - tokens),
            "token_basis": "Observed gateway usage; unreported provider usage is unavailable.",
        }

    def lookup(self, name, arguments):
        name = name.removeprefix("mcp__business__")
        with self.lock:
            value = super().lookup(name, arguments)
            return {**value, "operation_key": operation_key(name, arguments),
                    "tool_name": name, "arguments": deepcopy(arguments)}

    def call(self, name, arguments):
        name = name.removeprefix("mcp__business__")
        if name not in {"get_recovery_budget", "inspect_action_contract"}:
            return super().call(name, arguments)
        with self.lock:
            if self.count_request(name, arguments):
                return {"success": False, "error": "Shared physical tool budget exhausted.",
                        "remaining_budget": self.budget_snapshot()}
            if name == "get_recovery_budget":
                return {"success": True, "remaining_budget": self.budget_snapshot()}

            def observe(tool, params):
                # Only the reviewed public methods selected by inspect_candidate.
                # No env fields, private conflict flags, dry run or checker access.
                result = deepcopy(self.call(tool, params))
                self.event("public_observation", tool_name=tool, arguments=params, result=result)
                sequence = self.db.execute("SELECT last_insert_rowid()").fetchone()[0]
                self.db.commit()
                return {"tool_name": tool, "arguments": params, "result": result,
                        "call_id": f"target-event-{sequence}", "observation_sequence": sequence}

            value = inspect_candidate(self.task["task_id"], arguments["tool_name"],
                                      arguments["arguments"], observe)
            value["remaining_budget"] = self.budget_snapshot()
            self.event("action_inspection", **value)
            self.db.commit()
            return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--scenario", choices=["normal", "after", "revoke"], required=True)
    _base.Target = Target
    _base.serve(parser.parse_args())
