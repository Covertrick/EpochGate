"""Explicit adapters around frozen V3/V4 modules."""

import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
V4 = HERE.parent / "dynamic_recovery_v4"
sys.path.insert(1, str(V4))


def v4(name):
    key = "frozen_v4_" + name
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, V4 / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def configure_worker():
    from copy import deepcopy
    from loader import load
    worker = load("worker")
    if getattr(worker, "_v4b_configured", False):
        return worker
    worker._v4b_configured = True
    worker.EXTRA = deepcopy(worker.EXTRA)
    schema = next(x["function"] for x in worker.EXTRA
                  if x["function"]["name"] == "recovery_lookup")
    schema["parameters"]["properties"]["wait_for_resolution"] = {
        "type": "boolean",
        "description": "Wait for authoritative resolution when the original call is UNKNOWN."}
    schema["description"] += (
        " Use wait_for_resolution=true when UNKNOWN; do not submit a replacement "
        "for the same business request until CONFIRMED or certified ABSENT.")
    worker.INSTRUCTIONS += """
An UNKNOWN original outcome blocks all replacement writes for the same business
request, including writes with different arguments. Call recovery_lookup using
the exact original tool_name and arguments and wait_for_resolution=true to wait
for authoritative resolution. After ABSENT, inspect current business state and
authority before choosing a legal replacement. After CONFIRMED, preserve the
committed result and continue only the remaining task."""
    return worker
