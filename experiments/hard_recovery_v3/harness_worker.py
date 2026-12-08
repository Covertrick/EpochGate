"""Reuse the native Harness SDK loop with the common output budget."""
from bridge import V2, adapter
from pathlib import Path
import argparse
import sys
from config import redact

base = adapter(V2, "harness_worker")
base.__file__ = __file__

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
