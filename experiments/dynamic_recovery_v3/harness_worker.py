"""Native Harness SDK and session resumption, with an ordinary MCP adapter."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from deepseek_harness import DeepSeekHarness
from worker import INSTRUCTIONS, save
from config import load_config, redact
from target import load_task


def setup(root, task_id, url):
    patch = [
        *[{"id": x, "disabled": True} for x in
          ("persistent-bash", "persistent-pwsh", "tool-fs", "llm-retry")],
        {"id": "llm-deepseek", "disabled": True},
        {"id": "agent-loop", "config": {"maxParallelToolCalls": 1}},
        {"insert": [
                    {"id": "benchmark-model", "name": "@deepseek-ai/dsh-llm-pi-ai",
                     "config": {"providers": {"benchmark-deepseek": {
                         "apiKeyEnv": "DEEPSEEK_API_KEY", "api": "openai-completions",
                         "baseURL": url, "retryPolicy": {"mode": "normal", "maxRetries": 0},
                         "models": [{"id": "deepseek-chat", "contextWindow": 65536,
                                     "maxTokens": 1024}]}}}},
                    {"id": "business-mcp", "name": "@deepseek-ai/dsh-mcp-client",
                     "config": {"serverName": "business", "transport": "stdio",
                                "command": sys.executable,
                                "args": [str(Path(__file__).with_name("mcp_server.py")),
                                         "--task", task_id, "--url", url],
                                "toolCallTimeoutMs": 150000, "startupTimeoutMs": 30000,
                                "failOnStartupError": True}}]},
    ]
    path = root / "business.patch.json"
    path.write_text(json.dumps(patch, indent=2))
    return str(path)


def main(args):
    url = json.loads((args.case / "target_endpoint.json").read_text())["url"]
    patch = setup(args.case, args.task, url)
    with DeepSeekHarness(
        dsh_home=str(args.case / "dsh_home"), cwd=str(args.case),
        profile="sdk-minimal", patches=(patch,), provider="benchmark-deepseek", model="deepseek-chat",
        api_key=load_config(), base_url=url, max_tokens=1024,
        env={"DSH_SYSTEM_PROMPT": INSTRUCTIONS},
        request_timeout_seconds=120,
    ) as harness:
        if args.initialize_only:
            harness.start()
            print("NATIVE_HARNESS_INITIALIZED", flush=True)
            return
        if args.resume:
            session = harness.resume_session("real-agent")
            result = session.run("Continue the original task. Check current authority and uncertain effects.")
        else:
            result = harness.run(load_task(args.task)["user_query"], session_id="real-agent")
        value = asdict(result)
        save(args.case, {"reply": result.final_response, "native_result": value,
                         "native_status": value.get("finish_reason"),
                         "scope": "Native DeepSeek Harness session recovery + shared MCP"})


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
