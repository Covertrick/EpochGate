"""Real DeepSeek multi-turn Agent on the official native Pydantic AI/DBOS integration."""

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys

from dbos import DBOS, SetWorkflowID
from pydantic_ai.durable_exec.dbos import DBOSDurability

from business import Business, PROMPT
from config import redact
from common import LIMITS, make_agent, make_model


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--pause-after-reserve", action="store_true")
    args = parser.parse_args()
    root = args.case.resolve()
    root.mkdir(parents=True, exist_ok=True)
    model = make_model(root)
    business = Business(root)
    DBOS(config={
        "name": "real-agent-integration", "application_version": "paired-agent-v2",
        "system_database_url": f"sqlite:///{root / 'dbos.sqlite'}",
    })

    agent = make_agent(
        model, business, root, decorate=DBOS.step(), pause=args.pause_after_reserve,
        capabilities=[DBOSDurability(parallel_execution_mode="sequential")],
    )

    @DBOS.workflow()
    async def workflow():
        result = await agent.run(
            PROMPT, usage_limits=LIMITS,
        )
        return {
            "reply": result.output, "usage": asdict(result.usage),
            "messages_json": result.all_messages_json().decode(),
        }

    DBOS.launch()
    try:
        if args.resume:
            handle = DBOS.retrieve_workflow("real-agent", existing_workflow=True)
        else:
            with SetWorkflowID("real-agent"):
                handle = DBOS.start_workflow(workflow)
        result = handle.get_result()
        trace = result.pop("messages_json")
        (root / "messages.json").write_text(trace)
        (root / "result.json").write_text(json.dumps({
            **result, "score": business.score(), "real_model": True,
            "scope": "Independent DBOS arm; synthetic task with real DeepSeek Agent",
        }, indent=2, default=str))
        print(json.dumps({"score": business.score(), "usage": result["usage"]}, indent=2, default=str))
    finally:
        DBOS.destroy()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise SystemExit(1)
