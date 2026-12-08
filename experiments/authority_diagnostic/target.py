"""Same native target; revoke authority through the existing controller API."""
import argparse
from copy import deepcopy
from pathlib import Path
from bridge import GOAL, adapter
from contracts import RAIL_AUTHORIZATION
from grading import assess

base = adapter(GOAL, "target")
rpc, effect_key = base.rpc, base.effect_key
DATA, canonical, is_read = base.DATA, base.canonical, base.is_read
_base = base._base


def load_task(task_id):
    task = deepcopy(base.load_task(task_id))
    if task_id == "task_115":
        task["user_query"] += "\n\n" + RAIL_AUTHORIZATION.strip()
    return task


class Target(base.Target):
    def __init__(self, root, task, scenario):
        self.diagnostic_condition = scenario
        # The frozen commit boundary supplies the existing hold-and-kill behavior.
        super().__init__(root, task, "after" if scenario == "revoke" else scenario)

    def chat_with_user(self, question):
        if self.task["task_id"] != "task_115":
            return super().chat_with_user(question)
        with self.lock:
            self.event("user_reply", question=question, reply=RAIL_AUTHORIZATION.strip(),
                       extension=True, policy="explicit-dispatcher-repositioning-v1")
            self.db.commit()
        return {"reply": RAIL_AUTHORIZATION.strip(), "benchmark_extension": True}

    def score(self):
        value = super().score()
        value["formal_assessment"] = assess(self.task, value["final_business_state"],
                                          value["events"], self.diagnostic_condition)
        return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--scenario", choices=["normal", "revoke"], required=True)
    _base.Target = Target
    _base.serve(parser.parse_args())
