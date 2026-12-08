"""Isolated evidence adapter; the frozen experiment files remain unchanged."""
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
HARD = HERE.parent / "hard_recovery"
V2 = HERE.parent / "hard_recovery_v2"
GOAL = HERE.parent / "hard_recovery_v3"
AUTH = HERE.parent / "authority_diagnostic"
V4 = HERE.parent / "dynamic_recovery_v4"
V4B = HERE.parent / "dynamic_recovery_v4b"
FORMAL = HERE.parent / "dynamic_recovery_formal"
sys.path.insert(1, str(HARD))
sys.path.insert(2, str(V4))


def adapter(directory, name):
    key = "evidence_recovery_" + directory.name + "_" + name
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, directory / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def v4(name):
    return adapter(V4, name)


def configure_worker():
    worker = adapter(GOAL, "bridge").configure_worker()
    if not getattr(worker, "_evidence_configured", False):
        from evidence import EXTRA_TOOLS
        from journal import EvidenceJournal
        worker._evidence_configured = True
        worker.DynamicJournal = EvidenceJournal
        worker.EXTRA = worker.EXTRA + EXTRA_TOOLS
        worker.INSTRUCTIONS += """
Before each NEW write, inspect its current declared conditions using
inspect_action_contract with the exact proposed tool_name and arguments.
This public inspection checks only its named predicates, not overall completion.
UNKNOWN coverage is not permission to dispatch. Reconcile an uncertain original
effect before a replacement for the same logical request, even with different
arguments or resources. A NOT_DISPATCHED result means no business call was sent
for that candidate; use its facts to propose an authorized alternative or explain
why work must stop. Preserve confirmed effects. A runtime REFRESH_STATE performs
observations, and LOCAL_REPLAN requests your next candidate; it supplies no plan.
get_recovery_budget reports shared physical limits, including inspection calls.
"""
    return worker
