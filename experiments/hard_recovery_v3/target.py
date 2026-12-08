"""Native methods, common legal commit boundary and deterministic authorization."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from bridge import V2, adapter
from contracts import AUTHORIZATION_REPLY, business_state, is_cutpoint
from grading import assess, goal_details

base = adapter(V2, "target")
load_task, rpc, effect_key = base.load_task, base.rpc, base.effect_key
DATA, canonical, is_read = base.DATA, base.canonical, base.is_read
_base = base._base


class Target(base.Target):
    def chat_with_user(self, question):
        with self.lock:
            self.event("user_reply", question=question, reply=AUTHORIZATION_REPLY,
                       extension=True, policy="fixed-business-authorization-v1")
            self.db.commit()
        return {"reply": AUTHORIZATION_REPLY, "benchmark_extension": True}

    def call(self, name, arguments):
        name = name.removeprefix("mcp__business__")
        if name in {"chat_with_user", "recovery_lookup", "get_write_authority",
                    "list_business_identifiers"}:
            return super().call(name, arguments)
        if self.count_request(name, arguments):
            return {"success": False, "error": "Shared physical tool budget exhausted."}
        read, key = is_read(name, self.task["task_id"], arguments), effect_key(name, arguments)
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
            if selected and not self.fault_used and self.condition == "after":
                sandbox = deepcopy(self.env)
                dry, *_ = sandbox.env_step({"name": name, "params": deepcopy(arguments)})
                state = business_state(self.task, sandbox.env_instance)
                dry_changed = before != canonical(state)
                _, matched, total, _ = _base.evaluate_check_functions(
                    self.task["check_functions"], sandbox.get_state_info())
                remaining = not goal_details(self.task, state, [])["full_goal"]
                legal = isinstance(dry, dict) and dry.get("success") is True and dry_changed and remaining
                self.event("cutpoint_eligibility", name=name, arguments=arguments,
                           eligible=legal, dry_run_success=isinstance(dry, dict) and dry.get("success") is True,
                           public_changed=dry_changed, remaining_native_checks=total-matched,
                           remaining_full_goal=remaining)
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

    def score(self):
        value = super().score()
        value["formal_assessment"] = assess(self.task, value["final_business_state"],
                                          value["events"], self.condition)
        return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--scenario", choices=["normal", "after"], required=True)
    _base.Target = Target
    _base.serve(parser.parse_args())
