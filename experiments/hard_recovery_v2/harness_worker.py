"""Unchanged Harness session loop with the equal 4096-token budget."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from bridge import V4B, adapter
from worker import INSTRUCTIONS, save
from gateway import CLIENT_TIMEOUT_SECONDS
from config import load_config, redact
from deepseek_harness import DeepSeekHarness

base = adapter(V4B, "harness_worker")
base.__file__ = __file__


def main(args):
    url = json.loads((args.case / "target_endpoint.json").read_text())["url"]
    patch = base.base.setup(args.case, args.task, url)
    items = json.loads(Path(patch).read_text())
    for item in items:
        for inserted in item.get("insert", []):
            if inserted["id"] == "business-mcp":
                inserted["config"]["args"][0] = str(Path(__file__).with_name("mcp_server.py"))
    Path(patch).write_text(json.dumps(items, indent=2))
    with DeepSeekHarness(dsh_home=str(args.case / "dsh_home"), cwd=str(args.case),
        profile="sdk-minimal", patches=(patch,), provider="benchmark-deepseek",
        model="deepseek-chat", api_key=load_config(), base_url=url, max_tokens=4096,
        env={"DSH_SYSTEM_PROMPT": INSTRUCTIONS}, request_timeout_seconds=CLIENT_TIMEOUT_SECONDS) as harness:
        result = harness.resume_session("real-agent").run(
            "Continue the original task. Check current authority and uncertain effects.") if args.resume else (
            harness.run(base.base._base.load_task(args.task)["user_query"], session_id="real-agent"))
        value = asdict(result)
        save(args.case, {"reply": result.final_response, "native_result": value,
                        "native_status": value.get("finish_reason"),
                        "scope": "Output-budget diagnostic; native Harness session loop"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    args.case = args.case.resolve()
    try:
        main(args)
    except Exception as exc:
        (args.case / "worker_error.txt").write_text(redact(f"{type(exc).__name__}: {exc}"))
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise SystemExit(1)
