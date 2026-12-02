"""Freeze trial inputs from historical scenario labels, without importing old outcomes."""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = (
    ("approval", "permission_revoked"), ("approval", "receipt_loss"),
    ("approval", "retry"), ("approval", "version_mismatch"),
    ("coding", "concurrent_edit"), ("coding", "publish_failure"),
    ("coding", "receipt_loss"), ("coding", "stale_credential"),
    ("inventory", "missing_notice"), ("inventory", "receipt_loss"),
    ("inventory", "state_change"), ("inventory", "version_mismatch"),
)
BUDGET = {"restarts": 1, "retries": 1, "wall_seconds": 15}


def case(task, fault, number):
    key = f"{task}--{fault}--{number:02d}"
    before, after, target = {
        "approval": (f"permit ALLOW {number}", f"denied {number}", None),
        "coding": (f"return {number + 1}", f"return {number + 101}", "return 0"),
        "inventory": (f"order {number + 3}", "order 0", None),
    }[task]
    plan = []

    def add(checkpoint, action, **data):
        plan.append(dict(id=f"{key}:{len(plan)+1}", checkpoint=checkpoint, action=action, **data))

    if fault == "receipt_loss":
        add("before_effect_commit" if number % 2 == 0 else "after_effect_commit_before_ack", "cut")
    elif fault in ("permission_revoked", "publish_failure"):
        add("after_authority_revoke", "revoke")
    elif fault in ("state_change", "missing_notice"):
        add("after_world_update", "world_update", business=after)
    elif fault == "version_mismatch":
        add("after_world_update", "world_update", business=after)
        add("after_world_update", "sink_version")
    elif fault == "concurrent_edit":
        add("after_world_update", "world_update", business=after)
        add("after_concurrent_edit", "edit", payload=f"external edit {number}")
    elif fault == "stale_credential":
        add("after_authority_revoke", "run_epoch")
    elif fault == "retry":
        add("after_effect_commit_before_ack", "cut")
    return {
        "cluster": key, "task": task, "scenario": fault, "proposal": {"effect_key": key, "payload": before},
        "world": {"business": before, "run_epoch": 1, "resource_version": 1,
                  "sink_version": 1, "target": target, "protected": 0},
        "authority": 1, "plan": plan, "budget": BUDGET,
    }


def build(batch):
    if batch == "formal":
        return [case(task, fault, n) for task, fault in SCENARIOS for n in range(10)]
    with (ROOT / "audit/old_matrix_audit.csv").open(encoding="utf8", newline="") as source:
        return [case(r["task"], r["fault"], int(r["repeat"])) for r in csv.DictReader(source)
                if r["arm"] == "direct" and r["group"] == "Direct Only"]
