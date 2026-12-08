"""Load accepted adapters and frozen recovery cores by explicit paths."""

import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
V4 = HERE.parent / "dynamic_recovery_v4"
V4B = HERE.parent / "dynamic_recovery_v4b"
sys.path.insert(1, str(V4))


def adapter(directory, name):
    key = directory.name + "_formal_import_" + name
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, directory / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def v4(name):
    return adapter(V4, name)


def configure_worker():
    # The accepted schema/prompt patch applies equally to all three arms.
    accepted = adapter(V4B, "bridge")
    worker = accepted.configure_worker()
    if not getattr(worker, "_formal_prompt_configured", False):
        worker._formal_prompt_configured = True
        worker.INSTRUCTIONS += """
For gate pickup, verify the actual container position with the control tower
before correcting a mismatched appointment and releasing the container.
For cold-chain diversions, preserve 2–8 C storage, verify an active reciprocal
agreement with the original MRDC destination, cancel obsolete appointments,
and book one appointment matching the revised shipment destination before
shipment expiry. Capacity-status queries remain live observations rather
than idempotent user-write receipts.
Use only the native task tools. Never invent a completed physical operation."""
    return worker
