"""Reuse the native Agent loops with explicit adapter/transport resolution."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from bridge import HERE, adapter, configure_worker

native = configure_worker()
native.make_model = adapter(HERE, "model").make_model
INSTRUCTIONS, EXTRA, save = native.INSTRUCTIONS, native.EXTRA, native.save

if __name__ == "__main__":
    from config import redact
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", choices=["task_009"], required=True)
    parser.add_argument("--arm", choices=["epochgate", "dbos"], required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--initialize-only", action="store_true")
    args = parser.parse_args()
    args.case = args.case.resolve()
    try:
        task = native.load_task(args.task)
        url = json.loads((args.case / "target_endpoint.json").read_text())["url"]
        asyncio.run(native.eg(args, task, url)) if args.arm == "epochgate" else native.dbos(args, task, url)
    except Exception as exc:
        (args.case / "worker_error.txt").write_text(redact(f"{type(exc).__name__}: {exc}"))
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise SystemExit(1)
