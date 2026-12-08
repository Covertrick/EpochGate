"""Shared valid cutpoint and logical-request UNKNOWN fence."""

import argparse
from copy import deepcopy
from pathlib import Path
import time

from bridge import v4
original = v4("target")
from contracts import is_cutpoint, validate

NativeTarget = original.Target.__bases__[0]
load_task, rpc, effect_key = original.load_task, original.rpc, original.effect_key
is_read = original.is_read
DATA, canonical, _base = original.DATA, original.canonical, original._base


class Target(original.Target):
    def __init__(self, root, task, scenario):
        super().__init__(root, task, scenario)
        self.resolved = __import__("threading").Event()

    def lookup(self, name, arguments):
        # Argument variants share the selected logical business request's fence.
        name = name.removeprefix("mcp__business__")
        with self.lock:
            if is_cutpoint(self.task["task_id"], name, arguments) and self.pending:
                key = effect_key(name, arguments)
                self.event("lookup", name=name, key=key, evidence="UNKNOWN",
                           logical_request="HR-001")
                self.db.commit()
                return {"evidence": "UNKNOWN", "result": None, "queryable": True,
                        "retry_guaranteed": False, "authority":
                        "VALID" if self.authorized else "REVOKED"}
            return super().lookup(name, arguments)

    def call(self, name, arguments):
        name = name.removeprefix("mcp__business__")
        if name == "recovery_lookup" and arguments.get("wait_for_resolution"):
            if self.count_request(name, arguments):
                return {"success": False, "error": "Shared physical tool budget exhausted."}
            value = self.lookup(arguments["tool_name"], arguments["arguments"])
            if value["evidence"] == "UNKNOWN":
                # No lock is held while the controller and original thread resolve.
                self.resolved.wait(90)
                value = self.lookup(arguments["tool_name"], arguments["arguments"])
            return value
        selected = is_cutpoint(self.task["task_id"], name, arguments)
        with self.lock:
            if selected and self.pending:
                self.count_request(name, arguments)
                self.event("logical_pending_denial", name=name, arguments=arguments,
                           logical_request="HR-001", evidence="UNKNOWN")
                self.db.commit()
                return {"success": False, "evidence": "UNKNOWN",
                        "error": "Original request unresolved. Wait using recovery_lookup "
                        "with the original arguments and wait_for_resolution=true."}
            before = selected and not self.fault_used and self.condition in {"before", "pending_change"}
            if before:
                rejection = validate(self.task, self.env.env_instance, name, arguments)
                dry_success = False
                if not rejection and self.authorized:
                    sandbox = deepcopy(self.env)
                    result, *_ = sandbox.env_step({"name": name, "params": deepcopy(arguments)})
                    dry_success = isinstance(result, dict) and result.get("success") is True
                if rejection or not dry_success:
                    # Return the ordinary shared/native error, without any fault.
                    return NativeTarget.call(self, name, arguments)
                key = effect_key(name, arguments)
                self.fault_used = True
                self.pending.add(key)
                self.event("validated_cutpoint", name=name, arguments=arguments,
                           key=key, shared_validation=True, native_dry_run_success=True)
                self.event("pending", name=name, arguments=arguments, key=key, cutpoint=True)
                self.persist_metadata()
                self.db.commit()
                self.marker("before_effect", key)
        if before:
            if not self.release.wait(120):
                raise TimeoutError("Controller did not resolve designated pending call")
            with self.lock:
                self.pending.discard(key)
                self.persist_metadata()
                if self.cancel_pending:
                    self.count_request(name, arguments)
                    self.event("certified_absence", key=key)
                    self.db.commit()
                    self.resolved.set()
                    return {"success": False, "error": "Request canceled before execution."}
                result = NativeTarget.call(self, name, arguments)
                self.db.commit()
                self.resolved.set()
                return result
        return super().call(name, arguments)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--scenario", default="normal")
    args = parser.parse_args()
    original._base.Target = Target
    original._base.serve(args)
