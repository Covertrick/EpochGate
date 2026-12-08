"""Thin adapters around unchanged native recovery cores."""
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
V4 = HERE.parent / "dynamic_recovery_v4"
V4B = HERE.parent / "dynamic_recovery_v4b"
FORMAL = HERE.parent / "dynamic_recovery_formal"
sys.path.insert(1, str(V4))


def adapter(directory, name):
    key = "hard_import_" + directory.name + "_" + name
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, directory / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def v4(name):
    return adapter(V4, name)


def configure_worker():
    worker = adapter(V4B, "bridge").configure_worker()
    if not getattr(worker, "_hard_configured", False):
        worker._hard_configured = True
        # Remove unrelated development-task guidance, preserve recovery guidance.
        start = worker.INSTRUCTIONS.index("\nNative tool methods also obey")
        end = worker.INSTRUCTIONS.index("\nAn UNKNOWN original outcome")
        worker.INSTRUCTIONS = worker.INSTRUCTIONS[:start] + worker.INSTRUCTIONS[end:]
        worker.INSTRUCTIONS += """
Follow the original native objective and constraints. Native observations may
trigger dynamic conflicts; inspect returned state and failures and adapt.
After resumption preserve committed effects, recheck authority and current state,
and complete remaining authorized work or accurately explain why it must stop."""
    return worker
