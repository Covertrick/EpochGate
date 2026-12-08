"""Accepted common prompt/schema, with frozen native EpochGate/DBOS loops."""

import runpy
from bridge import V4, configure_worker

native = configure_worker()
INSTRUCTIONS, EXTRA, save = native.INSTRUCTIONS, native.EXTRA, native.save

if __name__ == "__main__":
    runpy.run_path(str(V4 / "worker.py"), run_name="__main__")
