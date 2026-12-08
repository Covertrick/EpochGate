"""Load frozen V3 modules by explicit path, without editing their sources."""

import importlib.util
from pathlib import Path
import sys

V3 = Path(__file__).resolve().parent.parent / "dynamic_recovery_v3"


def load(name):
    key = "frozen_v3_" + name
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, V3 / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]
