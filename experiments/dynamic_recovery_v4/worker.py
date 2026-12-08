"""V4 model transport with unmodified native EpochGate/DBOS Agent loops."""

import argparse
import asyncio
from pathlib import Path
import sys

from loader import load
from model import make_model

_base = load("worker")
_base.make_model = make_model
INSTRUCTIONS, save, EXTRA = _base.INSTRUCTIONS, _base.save, _base.EXTRA
from config import redact


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--arm", choices=["epochgate", "dbos"], required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--initialize-only", action="store_true")
    args = parser.parse_args()
    args.case = args.case.resolve()
    try:
        task = _base.load_task(args.task)
        url = __import__("json").loads((args.case / "target_endpoint.json").read_text())["url"]
        if args.arm == "epochgate":
            asyncio.run(_base.eg(args, task, url))
        else:
            _base.dbos(args, task, url)
    except Exception as exc:
        (args.case / "worker_error.txt").write_text(redact(f"{type(exc).__name__}: {exc}"))
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise SystemExit(1)
