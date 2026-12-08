"""Native Harness SDK/session with provider timeout set explicitly."""

import argparse
import json
from pathlib import Path
import sys

from gateway import CLIENT_TIMEOUT_SECONDS
from loader import load
from worker import INSTRUCTIONS, save
from config import load_config, redact
from deepseek_harness import DeepSeekHarness

_base = load("harness_worker")


def setup(root, task_id, url):
    path = _base.setup(root, task_id, url)
    patch = json.loads(Path(path).read_text())
    for item in patch:
        for inserted in item.get("insert", []):
            if inserted["id"] == "benchmark-model":
                provider = inserted["config"]["providers"]["benchmark-deepseek"]
                provider["timeoutMs"] = CLIENT_TIMEOUT_SECONDS * 1000
                provider["streamIdleTimeoutMs"] = CLIENT_TIMEOUT_SECONDS * 1000
            if inserted["id"] == "business-mcp":
                inserted["config"]["args"][0] = str(Path(__file__).with_name("mcp_server.py"))
                inserted["config"]["toolCallTimeoutMs"] = 300000
    Path(path).write_text(json.dumps(patch, indent=2))
    return path


def main(args):
    url = json.loads((args.case / "target_endpoint.json").read_text())["url"]
    patch = setup(args.case, args.task, url)
    with DeepSeekHarness(
        dsh_home=str(args.case / "dsh_home"), cwd=str(args.case), profile="sdk-minimal",
        patches=(patch,), provider="benchmark-deepseek", model="deepseek-chat",
        api_key=load_config(), base_url=url, max_tokens=1024,
        env={"DSH_SYSTEM_PROMPT": INSTRUCTIONS},
        request_timeout_seconds=CLIENT_TIMEOUT_SECONDS,
    ) as harness:
        if args.initialize_only:
            harness.start()
            return
        if args.resume:
            result = harness.resume_session("real-agent").run(
                "Continue the original task. Check current authority and uncertain effects.")
        else:
            result = harness.run(_base.load_task(args.task)["user_query"], session_id="real-agent")
        from dataclasses import asdict
        value = asdict(result)
        save(args.case, {"reply": result.final_response, "native_result": value,
                         "native_status": value.get("finish_reason"),
                         "scope": "Native Harness with V4 deadline gateway"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--initialize-only", action="store_true")
    args = parser.parse_args()
    args.case = args.case.resolve()
    try:
        main(args)
    except Exception as exc:
        (args.case / "worker_error.txt").write_text(redact(f"{type(exc).__name__}: {exc}"))
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise SystemExit(1)
