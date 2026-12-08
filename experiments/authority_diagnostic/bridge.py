"""Isolated authorization diagnosis around the frozen native recovery adapters."""
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
HARD = HERE.parent / "hard_recovery"
V2 = HERE.parent / "hard_recovery_v2"
GOAL = HERE.parent / "hard_recovery_v3"
V4 = HERE.parent / "dynamic_recovery_v4"
V4B = HERE.parent / "dynamic_recovery_v4b"
FORMAL = HERE.parent / "dynamic_recovery_formal"
sys.path.insert(1, str(HARD))
sys.path.insert(2, str(V4))


def adapter(directory, name):
    key = "authority_diagnostic_" + directory.name + "_" + name
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, directory / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def v4(name):
    return adapter(V4, name)


def configure_worker():
    return adapter(GOAL, "bridge").configure_worker()
