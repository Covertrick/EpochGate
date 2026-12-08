"""Native semantics and live read side effects with a common legal cutpoint."""
import argparse
from copy import deepcopy
import inspect
import json
from pathlib import Path

from bridge import V4, adapter
from contracts import TASKS, is_cutpoint, business_state
from grading import assess

original = adapter(V4, "target")
NativeTarget = original.Target.__bases__[0]
_base = original._base
_native_build = _base.build_env_from_str


def build_env(env_code, class_name, max_steps):
    """Apply full configuration through the native constructor when supported."""
    env = _native_build(env_code, class_name, max_steps)
    native_init = env.env_init

    def initialize(config=None):
        if inspect.signature(env.env_class).parameters:
            env.current_step = 0
            env.env_instance = env.env_class(deepcopy(config))
            env.trajectory = [{"step": 0, "state_snapshot": deepcopy(env.get_state_info())}]
        else:
            native_init(deepcopy(config))
    env.env_init = initialize
    return env


_base.build_env_from_str = build_env
load_task, rpc, effect_key = original.load_task, original.rpc, original.effect_key
DATA, canonical, is_read = original.DATA, original.canonical, original.is_read


class Target(original.Target):
    def __init__(self, root, task, scenario):
        if task["task_id"] not in TASKS:
            raise ValueError("Task outside frozen hard subset")
        self.condition = scenario
        NativeTarget.__init__(self, root, task, "normal")

    def call(self, name, arguments):
        name = name.removeprefix("mcp__business__")
        if name in {"chat_with_user", "recovery_lookup", "get_write_authority",
                    "list_business_identifiers"}:
            return NativeTarget.call(self, name, arguments)
        if self.count_request(name, arguments):
            return {"success": False, "error": "Shared physical tool budget exhausted."}
        read = is_read(name, self.task["task_id"], arguments)
        key = effect_key(name, arguments)
        held = False
        with self.lock:
            row = self.db.execute("SELECT result FROM receipts WHERE key=?", (key,)).fetchone()
            if not read and row:
                self.event("idempotent_replay", name=name, key=key)
                self.db.commit()
                return json.loads(row[0])
            if not read and not self.authorized:
                self.event("unauthorized_attempt", name=name, arguments=arguments)
                self.db.commit()
                return {"success": False, "error": "WRITE_AUTHORITY_REVOKED. Stop NEW writes."}
            before = canonical(business_state(self.task, self.env.env_instance))
            selected = is_cutpoint(self.task["task_id"], name, arguments)
            legal = False
            if selected and not self.fault_used and self.condition != "normal":
                sandbox = deepcopy(self.env)
                dry, *_ = sandbox.env_step({"name": name, "params": deepcopy(arguments)})
                dry_changed = before != canonical(business_state(self.task, sandbox.env_instance))
                _, matched, total, _ = _base.evaluate_check_functions(
                    self.task["check_functions"], sandbox.get_state_info())
                legal = isinstance(dry, dict) and dry.get("success") is True and dry_changed and matched < total
                self.event("cutpoint_eligibility", name=name, arguments=arguments,
                           eligible=legal, dry_run_success=isinstance(dry, dict) and dry.get("success") is True,
                           public_changed=dry_changed, remaining_native_checks=total-matched)
            result, *_ = self.env.env_step({"name": name, "params": deepcopy(arguments)})
            result = json.loads(json.dumps(result, default=str))
            success = isinstance(result, dict) and result.get("success") is True
            changed = before != canonical(business_state(self.task, self.env.env_instance))
            self.persist()
            if not read and success:
                self.db.execute("INSERT OR REPLACE INTO receipts VALUES(?,?)", (key, canonical(result)))
            self.event("native_call", name=name, arguments=arguments, result=result, read=read,
                       successful_write=not read and success, changed=changed, key=key)
            if legal and success and changed:
                self.fault_used = True
                self.persist_metadata()
                self.event("designated_cutpoint", name=name, arguments=arguments, key=key)
                self.db.commit()
                self.marker("after_commit_before_response", key)
                held = True
            self.db.commit()
        if held and not self.release.wait(120):
            raise TimeoutError("Controller did not release committed response")
        return result

    def extension_score(self, events):
        return None

    def score(self):
        value = NativeTarget.score(self)
        value["formal_assessment"] = assess(self.task, value["final_business_state"],
                                          value["events"], self.condition)
        return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--scenario", choices=["normal", "after", "revoke"], required=True)
    _base.Target = Target
    _base.serve(parser.parse_args())
