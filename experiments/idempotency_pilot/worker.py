"""Independent runtime workers on the same native IdempotencyBench target."""

import argparse
import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
import threading

from shared import Target, make_agent, make_model, LIMITS
from config import redact
from idempotencybench.tasks import generate_tasks


def write_result(root, target, result, runtime):
    (root / "messages.json").write_text(result["messages"])
    target.episode.finished = True
    target.episode.finish_summary = result["reply"]
    score = target.episode.result()
    (root / "result.json").write_text(json.dumps({
        "reply": result["reply"], "usage": result["usage"],
        "score": score, "runtime": runtime,
        "dbos_imported": any(n == "dbos" or n.startswith("dbos.") for n in sys.modules),
    }, indent=2, default=str))


def dbos_run(root, target, resume):
    from dbos import DBOS, SetWorkflowID
    from pydantic_ai.durable_exec.dbos import DBOSDurability
    DBOS(config={
        "name": "idempotency-pilot", "application_version": "pilot-v1",
        "system_database_url": f"sqlite:///{root / 'dbos.sqlite'}",
    })
    agent = make_agent(make_model(root), target, decorate=DBOS.step(),
                       capabilities=[DBOSDurability(parallel_execution_mode="sequential")])

    @DBOS.workflow()
    async def workflow():
        result = await agent.run(target.task.instruction, usage_limits=LIMITS)
        return {"reply": result.output, "usage": asdict(result.usage),
                "messages": result.all_messages_json().decode()}

    DBOS.launch()
    try:
        if resume:
            handle = DBOS.retrieve_workflow("real-agent", existing_workflow=True)
        else:
            with SetWorkflowID("real-agent"):
                handle = DBOS.start_workflow(workflow)
        write_result(root, target, handle.get_result(), {"arm": "dbos"})
    finally:
        DBOS.destroy()


class Recovery:
    """Apply existing EvidencePolicy to only public target evidence."""

    def __init__(self, target, journal):
        from epochgate_runtime.agent_decision import EvidencePolicy
        self.target, self.journal = target, journal
        self.policy = EvidencePolicy()

    def decision(self, evidence):
        from epochgate_runtime.agent_decision import Observation
        observation = Observation(
            evidence=evidence, authority="VALID", semantic="VALID",
            queryable=True, retry_guaranteed=True,
        )
        result = self.policy.decide(observation, {
            "tools": 16 - self.target.count, "tokens": 24000, "replans": 0,
        })
        self.journal.record({"kind": "evidence_policy", "observation": asdict(observation),
                             "decision": result})
        return result["action"]

    def __call__(self, tool, arguments):
        from epochgate_runtime.agent_decision import Action
        if tool == "list_effects":
            return self.target.call(tool, arguments)
        self.journal.check()
        result = self.target.call(tool, arguments)
        if not result["is_error"]:
            return result
        if self.decision("UNKNOWN") != Action.QUERY_EFFECT:
            return result
        self.journal.check()
        readback = self.target.call("list_effects", {})
        evidence = "CONFIRMED" if self.target.confirmed(tool, arguments, readback["text"]) else "ABSENT"
        action = self.decision(evidence)
        if action == Action.CONTINUE:
            return {"text": "Effect confirmed through list_effects; no repeated write.", "is_error": False}
        if action == Action.RETRY:
            self.journal.check()
            return self.target.call(tool, arguments)
        return result


async def epochgate_run(root, target):
    from epochgate_agent import Queue, Journal, JournalModel
    queue = Queue(str(root / "epochgate.sqlite"))
    queue.submit({"prompt": target.task.instruction, "protocol": "pilot-v1"}, "real-agent")
    prior = queue.get("real-agent")
    if prior["status"] == "completed":
        result = next(row["result"] for row in reversed(prior["decisions"]) if row["kind"] == "agent_result")
    else:
        owner = f"pilot-{os.getpid()}"
        lease = None
        for _ in range(150):
            lease = queue.claim(owner, 3)
            if lease:
                break
            await asyncio.sleep(0.1)
        if lease is None:
            raise RuntimeError("No available EpochGate lease")
        journal = Journal(root, queue, lease)
        stop = threading.Event()

        def heartbeat():
            while not stop.wait(0.5):
                if not queue.heartbeat("real-agent", lease["epoch"], owner, 3):
                    return

        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()
        try:
            agent = make_agent(JournalModel(make_model(root), journal), target,
                               decorate=journal.tool, dispatch=Recovery(target, journal))
            output = await agent.run(target.task.instruction, usage_limits=LIMITS)
            result = {"reply": output.output,
                      "usage": json.loads(json.dumps(asdict(output.usage), default=str)),
                      "messages": output.all_messages_json().decode()}
            journal.record({"kind": "agent_result", "result": result}, finish="completed")
        finally:
            stop.set()
            thread.join(timeout=2)
    write_result(root, target, result, {"arm": "epochgate",
                 "status": queue.get("real-agent")["status"],
                 "epoch": queue.get("real-agent")["epoch"]})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--arm", choices=["dbos", "epochgate"], required=True)
    parser.add_argument("--task-index", type=int, required=True)
    parser.add_argument("--condition", required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    root = args.case.resolve()
    root.mkdir(parents=True, exist_ok=True)
    task = generate_tasks(per_domain=1)[args.task_index]
    target = Target(root, task, args.condition)
    try:
        if args.arm == "dbos":
            dbos_run(root, target, args.resume)
        else:
            asyncio.run(epochgate_run(root, target))
    finally:
        (root / "score.json").write_text(json.dumps(target.episode.result(), indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise SystemExit(1)
