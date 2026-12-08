"""Native DBOS Agent worker; all mutable experiment data live in a case directory."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages/runtime/src"))

from dbos import DBOS, SetWorkflowID
from pydantic_ai import Agent
from pydantic_ai.durable_exec.dbos import DBOSDurability
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from epochgate_runtime.ledger import RunLedger
from epochgate_runtime.recovery import reconcile
from epochgate_runtime.sink import EffectSink

TASKS = {
    "travel": ["reserve", "pay", "confirm"],
    "retail": ["reserve", "charge", "dispatch"],
    "publishing": ["stage", "index", "announce"],
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--arm", choices=["dbos", "epochgate"], required=True)
    parser.add_argument("--task", choices=TASKS, required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    root = args.case.resolve()
    root.mkdir(parents=True, exist_ok=True)
    ledger = RunLedger(root / "authority.sqlite")
    try:
        ledger.get_run("run")
    except KeyError:
        ledger.create_run("run")
    sink = EffectSink(root / "target.sqlite")
    actions = TASKS[args.task]

    def marker(point: str) -> None:
        if os.environ.get("FAULT_POINT") == point:
            path = root / "marker.json"
            with path.open("w") as handle:
                json.dump({"point": point, "pid": os.getpid()}, handle)
                handle.flush()
                os.fsync(handle.fileno())
            threading.Event().wait()

    DBOS(config={
        "name": "epochgate-recovery-pilot",
        "application_version": "acceptance-v1",
        "system_database_url": f"sqlite:///{root / 'dbos.sqlite'}",
    })

    @DBOS.step()
    def submit(index: int) -> dict:
        """Submit one ordered effect with a stable identity and live authority."""
        if not 0 <= index < len(actions):
            return {"status": "rejected", "reason": "index"}
        key = f"{args.task}:{index}"
        payload = json.dumps({"task": args.task, "action": actions[index]}, sort_keys=True)
        if index and sink.get(f"{args.task}:{index - 1}") is None:
            return {"status": "rejected", "reason": "predecessor"}
        marker(f"before_effect:{index}")
        state = ledger.get_run("run")
        if args.arm == "epochgate":
            remote = reconcile(
                ledger, sink, run_id="run", idempotency_key=key,
                fencing_token=state.fencing_token,
            )
            if remote["decision"] in {"confirmed_from_sink", "replay"}:
                result = {"status": "replayed", "receipt": remote["receipt"]}
            else:
                result = ledger.commit_authorized(
                    "run", idempotency_key=key, fencing_token=state.fencing_token,
                    state_version=state.state_version, sink=sink, payload=payload,
                )
        elif not state.eligible:
            result = {"status": "rejected", "reason": "authority"}
        else:
            result = sink.accept(key, expected_version=state.state_version, payload=payload)
        if result["status"] in {"accepted", "completed", "replayed"}:
            marker(f"after_effect:{index}")
        return result

    def model(messages, info):
        returns = [
            part for message in messages for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        with (root / "model_calls.jsonl").open("a") as handle:
            handle.write(json.dumps({"returns": len(returns), "pid": os.getpid()}) + "\n")
        if any(
            isinstance(part.content, dict) and part.content.get("status") == "rejected"
            for part in returns
        ):
            return ModelResponse(parts=[TextPart("stopped")])
        if len(returns) == len(actions):
            return ModelResponse(parts=[TextPart("completed")])
        if returns:
            marker(f"after_step:{len(returns) - 1}")
        return ModelResponse(parts=[
            ToolCallPart("submit", {"index": len(returns)}, tool_call_id=f"call-{len(returns)}")
        ])

    agent = Agent(
        FunctionModel(model, model_name="offline-recovery-fixture"),
        name="paired_recovery_agent", capabilities=[DBOSDurability()],
        tools=[submit],
    )

    @DBOS.workflow()
    async def task_workflow() -> str:
        result = await agent.run(f"Complete the ordered {args.task} task; stop on rejection.")
        return result.output

    DBOS.launch()
    try:
        if args.resume:
            handle = DBOS.retrieve_workflow("pilot", existing_workflow=True)
        else:
            with SetWorkflowID("pilot"):
                handle = DBOS.start_workflow(task_workflow)
        output = handle.get_result()
        result = {"output": output, "workflow_id": "pilot", "arm": args.arm}
        (root / "result.json").write_text(json.dumps(result))
    finally:
        DBOS.destroy()
        sink.close()
        ledger.close()


if __name__ == "__main__":
    main()
