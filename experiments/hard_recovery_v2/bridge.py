"""Output-budget diagnostic adapters; previous frozen experiments stay intact."""
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
HARD = HERE.parent / "hard_recovery"
V4 = HERE.parent / "dynamic_recovery_v4"
V4B = HERE.parent / "dynamic_recovery_v4b"
FORMAL = HERE.parent / "dynamic_recovery_formal"
sys.path.insert(1, str(HARD))
sys.path.insert(2, str(V4))


def adapter(directory, name):
    key = "output_diagnostic_" + directory.name + "_" + name
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, directory / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def v4(name):
    return adapter(V4, name)


def configure_worker():
    worker = adapter(HARD, "bridge").configure_worker()
    if not getattr(worker, "_output_diagnostic_configured", False):
        worker._output_diagnostic_configured = True
        worker.INSTRUCTIONS += """
Keep intermediate prose brief (at most 150 words per response). Use tools to
carry out the plan rather than stopping at a plan. When a feasible next step
requires a business preference or permission, ask chat_with_user; do not assume
that the objective is impossible before checking available alternatives.
Give a concise final status supported by actual tool results. Do not claim
completion of unexecuted work or force a physical operation by changing records."""
    return worker
