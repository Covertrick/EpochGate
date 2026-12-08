"""Accepted Harness SDK/session, with the formal common MCP catalog."""

import argparse
from pathlib import Path
import sys
from bridge import V4B, adapter
from worker import INSTRUCTIONS, save

base = adapter(V4B, "harness_worker")
base.INSTRUCTIONS = INSTRUCTIONS
base.__file__ = __file__
from config import redact

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    args.case = args.case.resolve()
    try:
        base.main(args)
    except Exception as exc:
        (args.case / "worker_error.txt").write_text(redact(f"{type(exc).__name__}: {exc}"))
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise SystemExit(1)
