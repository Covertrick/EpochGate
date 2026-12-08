"""Official DBOS workflow and step recovery for the same frozen Agent plan."""

import argparse
import json
from pathlib import Path
import sys

from dbos import DBOS, SetWorkflowID
from common import Target, marker, plan_for, versions_for


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    root = args.case.resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = Target(root, args.task)
    DBOS(config={
        "name": "independent-recovery", "application_version": "independent-v1",
        "system_database_url": f"sqlite:///{root / 'dbos.sqlite'}",
    })

    @DBOS.step()
    def submit(node):
        world = target.world()
        if any(world.get(key, {}).get("value") != value
               for key, value in node["preconditions"].items()):
            return {"status": "INVALID_PREDICATE"}
        return target.commit("pilot", None, None, node["step_id"], node["effect"],
                             versions_for(node, world), node["preconditions"])

    @DBOS.workflow()
    def workflow():
        for node in plan_for(args.task):
            result = submit(node)
            if result["status"] not in {"COMMITTED", "REPLAY"}:
                return "stopped"
            marker(root, f"after_step:{node['step_id']}")
        return "completed"

    DBOS.launch()
    try:
        if args.resume:
            handle = DBOS.retrieve_workflow("pilot", existing_workflow=True)
        else:
            with SetWorkflowID("pilot"):
                handle = DBOS.start_workflow(workflow)
        result = handle.get_result()
        assert not any(name.startswith("epochgate_runtime") for name in sys.modules)
        (root / "result.json").write_text(json.dumps({
            "output": result, "task": args.task, "runtime": "dbos", "epochgate_loaded": False,
            "runtime_database": "dbos.sqlite",
        }))
    finally:
        DBOS.destroy()


if __name__ == "__main__":
    main()
