"""Run production EpochGate takeover and evidence recovery without importing DBOS."""

import argparse
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages/runtime/src"))

from epochgate_runtime.durable import Queue
from epochgate_runtime.durable_worker import run_one
from common import Target, marker, plan_for


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    root = args.case.resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = Target(root, args.task)

    class InstrumentedQueue(Queue):
        """Forward state observation and add pause hooks; inherit recovery unchanged."""

        def world(self):
            return target.world()

        def record(self, job, epoch, worker, data, finish=None):
            result = super().record(job, epoch, worker, data, finish)
            if result and data.get("kind") == "evidence" and data.get("result") == "CONFIRMED":
                marker(root, f"after_step:{data['step']}")
            return result

    queue = InstrumentedQueue(root / "epochgate.sqlite")
    queue.submit({"plan": plan_for(args.task), "budget": {"tokens": 20000, "tools": 30, "replans": 3}}, "pilot")
    while queue.get("pilot")["status"] in {"queued", "running"}:
        if not run_one(queue, target, f"worker-{os.getpid()}", 0.5):
            time.sleep(0.02)
    snapshot = queue.get("pilot")
    output = "completed" if snapshot["status"] == "completed" else "stopped"
    assert not any(name == "dbos" or name.startswith("dbos.") for name in sys.modules)
    (root / "result.json").write_text(json.dumps({
        "output": output, "task": args.task, "runtime": "epochgate", "native_status": snapshot["status"],
        "dbos_loaded": False, "runtime_database": "epochgate.sqlite",
    }))


if __name__ == "__main__":
    main()
