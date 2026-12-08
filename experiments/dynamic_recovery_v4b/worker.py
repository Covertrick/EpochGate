"""Native recovery cores with an identical shared tool contract."""

import runpy
from bridge import configure_worker, V4
native = configure_worker()
INSTRUCTIONS, EXTRA, save = native.INSTRUCTIONS, native.EXTRA, native.save

if __name__ == "__main__":
    runpy.run_path(str(V4 / "worker.py"), run_name="__main__")
