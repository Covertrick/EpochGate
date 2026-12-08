"""Three bounded real-model transport checks, not business recovery evaluation."""

import argparse
import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from loader import load
from target import load_task, rpc
from worker import _base as native_worker
from harness_worker import setup, DeepSeekHarness, load_config
from config import redact

HERE = Path(__file__).resolve().parent
PROMPT = "Return exactly V4_TRANSPORT_OK. Do not call any tools."


def worker(root, arm):
    url = json.loads((root / "target_endpoint.json").read_text())["url"]
    os.environ["DEEPSEEK_BASE_URL"] = url
    task = load_task("task_210")
    task["user_query"] = PROMPT
    args = argparse.Namespace(case=root, resume=False)
    if arm == "epochgate":
        asyncio.run(native_worker.eg(args, task, url))
    elif arm == "dbos":
        native_worker.dbos(args, task, url)
    else:
        with DeepSeekHarness(
            dsh_home=str(root / "dsh_home"), cwd=str(root), profile="sdk-minimal",
            patches=(setup(root, "task_210", url),),
            provider="benchmark-deepseek", model="deepseek-chat",
            api_key=load_config(), base_url=url, max_tokens=1024,
            env={"DSH_SYSTEM_PROMPT": "Follow the user prompt exactly."},
            request_timeout_seconds=240,
        ) as harness:
            result = harness.run(PROMPT, session_id="transport-smoke")
            (root / "result.json").write_text(json.dumps(asdict(result), indent=2, default=str))


def main(out):
    ctl = load("controller")
    records = []
    for arm in ("epochgate", "dbos", "harness"):
        root = out / arm
        root.mkdir(parents=True, exist_ok=False)
        start = time.monotonic()
        with (root / "target.log").open("w") as target_log, (root / "worker.log").open("w") as log:
            target = ctl.launch([sys.executable, str(HERE / "target.py"), "--case", str(root),
                                 "--task", "task_210", "--scenario", "normal"], target_log)
            process = None
            try:
                ctl.wait_path(root / "target_endpoint.json", target)
                process = ctl.launch([sys.executable, str(HERE / "smoke.py"), "--worker",
                                      "--arm", arm, "--out", str(root)], log)
                try:
                    process.wait(timeout=300)
                except subprocess.TimeoutExpired:
                    ctl.kill(process)
                url = json.loads((root / "target_endpoint.json").read_text())["url"]
                value = rpc(url, "/score", {})
                (root / "score.json").write_text(json.dumps(value, indent=2))
                result = json.loads((root / "result.json").read_text()) if (root / "result.json").exists() else {}
                events = value["events"]
                reply = result.get("reply", result.get("final_response"))
                records.append({
                    "arm": arm, "exit_code": process.returncode, "reply": reply,
                    "passed": process.returncode == 0 and reply == "V4_TRANSPORT_OK",
                    "physical_model_calls": sum(e["kind"] == "api_attempt" for e in events),
                    "usage": [e for e in events if e["kind"] == "api_usage"],
                    "terminal": [e for e in events if e["kind"] == "api_terminal"],
                    "elapsed_seconds": time.monotonic() - start,
                    "native_business_writes": sum(bool(e.get("successful_write")) for e in events),
                    "scope": "Real model/native runtime transport only; no crash or business-goal test",
                })
                print(json.dumps(records[-1]), flush=True)
            finally:
                if process:
                    ctl.kill(process)
                ctl.kill(target)
        (out / "summary.json").write_text(json.dumps(records, indent=2))
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--arm")
    args = parser.parse_args()
    try:
        worker(args.out.resolve(), args.arm) if args.worker else main(args.out.resolve())
    except Exception as exc:
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise
