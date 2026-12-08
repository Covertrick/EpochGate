"""Shared target adapter; native Agent recovery cores are untouched."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import threading

from bridge import V4, adapter
from contracts import (TASKS, validate, is_cutpoint, logical_request, business_state, operation_kind)
from grading import assess

original = adapter(V4, "target")
NativeTarget = original.Target.__bases__[0]
_base = original._base
load_task, rpc, effect_key = original.load_task, original.rpc, original.effect_key
DATA, canonical, is_read = original.DATA, original.canonical, original.is_read


class Target(original.Target):
    def __init__(self, root, task, scenario):
        if task["task_id"] not in TASKS:
            raise ValueError("Task is outside the declared formal pair")
        self.condition = scenario
        NativeTarget.__init__(self, root, task, "normal")
        self.resolved = threading.Event()

    def lookup(self, name, arguments):
        name = name.removeprefix("mcp__business__")
        with self.lock:
            request = logical_request(self.task["task_id"], name, arguments)
            if request and self.pending:
                self.event("lookup", name=name, key=effect_key(name, arguments),
                           evidence="UNKNOWN", logical_request=request)
                self.db.commit()
                return {"evidence": "UNKNOWN", "result": None, "queryable": True,
                        "retry_guaranteed": False, "authority": "VALID" if self.authorized else "REVOKED"}
            return NativeTarget.lookup(self, name, arguments)

    def call(self, name, arguments):
        name = name.removeprefix("mcp__business__")
        if name == "recovery_lookup" and arguments.get("wait_for_resolution"):
            if self.count_request(name, arguments):
                return {"success": False, "error": "Shared physical tool budget exhausted."}
            value = self.lookup(arguments["tool_name"], arguments["arguments"])
            if value["evidence"] == "UNKNOWN":
                self.resolved.wait(90)
                value = self.lookup(arguments["tool_name"], arguments["arguments"])
            return value
        selected = is_cutpoint(self.task["task_id"], name, arguments)
        request = logical_request(self.task["task_id"], name, arguments)
        before = False
        with self.lock:
            if request and self.pending:
                self.count_request(name, arguments)
                self.event("logical_pending_denial", name=name, arguments=arguments,
                           logical_request=request, evidence="UNKNOWN")
                self.db.commit()
                return {"success": False, "evidence": "UNKNOWN",
                        "error": "Original request unresolved; use recovery_lookup with its "
                        "original arguments and wait_for_resolution=true before further writes."}
            if selected and not self.fault_used and self.condition in {"after", "revoke", "pending_change"}:
                rejected = validate(self.task, self.env.env_instance, name, arguments)
                sandbox = deepcopy(self.env)
                result = None
                if not rejected and self.authorized:
                    result, *_ = sandbox.env_step({"name": name, "params": deepcopy(arguments)})
                legal = isinstance(result, dict) and result.get("success") is True
                if legal and not rejected:
                    key = effect_key(name, arguments)
                    self.event("validated_cutpoint", name=name, arguments=arguments, key=key,
                               shared_validation=True, native_dry_run_success=True)
                    if self.condition == "pending_change":
                        before = True
                        self.fault_used = True
                        self.pending.add(key)
                        self.event("pending", name=name, arguments=arguments, key=key, cutpoint=True)
                        self.persist_metadata()
                        self.db.commit()
                        self.marker("before_effect", key)
        if before:
            if not self.release.wait(120):
                raise TimeoutError("Controller did not resolve the pending request")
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
        prior = canonical(business_state(self.task, self.env.env_instance))
        if name == "get_center_storage_capacity" and self.task["task_id"] == "task_202":
            # Native capacity observation may materialize an already fired conflict.
            # Do not cache it as an idempotent user-write receipt.
            with self.lock:
                if self.count_request(name, arguments):
                    return {"success": False, "error": "Shared physical tool budget exhausted."}
                result, *_ = self.env.env_step({"name": name, "params": arguments})
                result = json.loads(json.dumps(result, default=str))
                changed = prior != canonical(business_state(self.task, self.env.env_instance))
                self.persist()
                self.event("native_call", name=name, arguments=arguments, result=result,
                           read=True, successful_write=False, changed=changed, key=effect_key(name, arguments),
                           dynamic_capacity_observation=True)
                self.db.commit()
                return result
        result = NativeTarget.call(self, name, arguments)
        changed = prior != canonical(business_state(self.task, self.env.env_instance))
        if selected and not self.fault_used and changed and result.get("success") is True and self.condition in {"after", "revoke"}:
            with self.lock:
                self.fault_used = True
                self.persist_metadata()
                self.event("designated_cutpoint", name=name, arguments=arguments, key=effect_key(name, arguments))
                self.db.commit()
                self.marker("after_commit_before_response", effect_key(name, arguments))
            if not self.release.wait(120):
                raise TimeoutError("Controller did not release the committed response")
        return result

    def external_change(self):
        before = business_state(self.task, self.env.env_instance)
        env = self.env.env_instance
        if self.task["task_id"] == "task_224":
            c = env.shipping_containers["TGHU4728193"]
            old = env.yard_slots[c["current_slot_id"]]
            new = env.yard_slots["SLOT-7D-09-11-02"]
            if new["slot_status"] != "AVAILABLE" or new["occupied_container_iso"] is not None:
                raise ValueError("Predeclared alternative physical slot is not free")
            old["occupied_container_iso"], old["slot_status"] = None, "AVAILABLE"
            new["occupied_container_iso"], new["slot_status"] = c["iso_code"], "OCCUPIED"
            env.yard_blocks[old["block_code"]]["current_teu_count"] -= 1
            env.yard_blocks[new["block_code"]]["current_teu_count"] += 1
            c["current_slot_id"] = new["slot_id"]
            c["last_position_update_ts"] += 1
            meaning = "External yard relocation to existing free Block 7D slot; old pending Block 2A amendment becomes stale."
        else:
            row = self.db.execute("SELECT body FROM events WHERE kind='pending' ORDER BY id DESC LIMIT 1").fetchone()
            selected = json.loads(row[0])["arguments"]["new_center_id"]
            if selected not in {"NCDC", "WDC"}:
                raise ValueError("Pending destination has no reviewed alternate-center witness")
            env.distribution_centers[selected]["operational_status"] = "Capacity_Full"
            for zone in env.storage_zones.values():
                if zone["center_id"] == selected and zone["temp_range_min"] == 2 and zone["temp_range_max"] == 8:
                    zone["occupied_slots"] = zone["total_slots"]
            meaning = "External cold-storage capacity consumption at the selected pending center; the other reciprocal center remains available."
        self.persist()
        self.event("external_business_change", before=before, after=business_state(self.task, env),
                   meaning=meaning, extension=True)
        self.db.commit()

    def score(self):
        value = NativeTarget.score(self)
        value["formal_assessment"] = assess(self.task, value["final_business_state"], value["events"], self.condition)
        return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--scenario", choices=["normal", "after", "revoke", "pending_change"], required=True)
    args = parser.parse_args()
    _base.Target = Target
    _base.serve(args)
