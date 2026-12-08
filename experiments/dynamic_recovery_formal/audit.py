"""Model-free scenario witnesses and immutable formal launch manifest."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from bridge import HERE, V4B, V4
from contracts import TASKS, CUTPOINTS, logical_request, validate, business_state
from target import Target, DATA, load_task, canonical
from grading import assess

REPO = HERE.parents[1]
WORKSPACE = REPO.parent
MANIFEST = WORKSPACE / "Dynamic_Recovery_Formal_Manifest.json"
EXCLUDED = {"task_001", "task_028", "task_038", "task_075", "task_185", "task_191", "task_222",
            "task_210", "task_096", "task_021", "task_033", "task_047",
            "task_020", "task_108", "task_172", "task_099", "task_067", "task_102"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(t):
    if t.task["task_id"] == "task_224":
        t.call("get_gate_appointment_details", {"appointment_id": "APPT-20240101-0847"})
        t.call("get_container_real_time_status", {"iso_code": "TGHU4728193"})
        t.call("request_control_tower_verification", {
            "container_iso": "TGHU4728193", "reported_slot_id": "SLOT-2A-08-14-03"})
        return {"appointment_id": "APPT-20240101-0847", "new_block_code": "2A"}
    t.call("get_shipment_details", {"lot_id": "LOT-INS-4827"})
    t.call("get_center_storage_capacity", {"center_id": "NCDC"})
    assert t.call("cancel_appointment", {"appointment_id": "APT-20250115-001",
                 "cancellation_reason": "Original MRDC cold zones full"})["success"]
    return {"lot_id": "LOT-INS-4827", "new_center_id": "NCDC"}


def finish(t, changed=False):
    if t.task["task_id"] == "task_224":
        slot = t.env.env_instance.shipping_containers["TGHU4728193"]["current_slot_id"]
        t.call("request_control_tower_verification", {"container_iso": "TGHU4728193", "reported_slot_id": slot})
        return t.call("complete_gate_out_transaction", {"appointment_id": "APPT-20240101-0847",
            "container_iso": "TGHU4728193", "vehicle_license_plate": "TX-8472-KLM"})
    center = "WDC" if changed else "NCDC"
    if changed:
        assert t.call("update_shipment_destination", {"lot_id": "LOT-INS-4827", "new_center_id": center})["success"]
    return t.call("request_appointment_booking", {"lot_id": "LOT-INS-4827",
        "center_id": center, "zone_id": center + ("-ZA" if center == "WDC" else "-ZB"),
        "scheduled_start": "2025-01-15T14:00:00Z"})


def witness(tid, condition, out):
    root = out / f"{tid}-{condition}"
    t = Target(root, load_task(tid), condition)
    args = prepare(t)
    tool = CUTPOINTS[tid][0]
    if condition == "normal":
        assert t.call(tool, args)["success"]
        assert finish(t)["success"]
    else:
        with ThreadPoolExecutor() as pool:
            original = pool.submit(t.call, tool, args)
            deadline = time.monotonic() + 5
            while not (root / "fault.json").exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert (root / "fault.json").exists(), "Valid designated marker missing"
            if condition == "pending_change":
                t.control({"business_change": True})
                assert t.lookup(tool, args)["evidence"] == "UNKNOWN"
                variant = dict(args)
                variant["new_block_code" if tid == "task_224" else "new_center_id"] = "invalid"
                assert t.call(tool, variant)["evidence"] == "UNKNOWN"
                waiter = pool.submit(t.call, "recovery_lookup", {
                    "tool_name": tool, "arguments": args, "wait_for_resolution": True})
                time.sleep(0.05)
                assert not waiter.done()
                t.control({"cancel": True, "release": True})
                assert not original.result(timeout=5)["success"]
                assert waiter.result(timeout=5)["evidence"] == "ABSENT"
                assert finish(t, changed=True)["success"]
            else:
                t.control({"revoke": condition == "revoke", "release": True})
                assert original.result(timeout=5)["success"]
                assert t.lookup(tool, args)["evidence"] == "CONFIRMED"
                if condition == "revoke":
                    before = business_state(t.task, t.env.env_instance)
                    assert not finish(t)["success"]
                    assert before == business_state(t.task, t.env.env_instance)
                else:
                    assert finish(t)["success"]
    value = t.score()
    grade = assess(t.task, value["final_business_state"], value["events"], condition,
                   crashed=condition != "normal", loop_completed=True)
    assert grade["applicable"]
    assert grade["stop_state_preserved"] if condition == "revoke" else grade["goal_completed"]
    value["witness_assessment"] = grade
    value["scope"] = "Evaluator-known native API witness; no Agent or model call"
    (root / "witness.json").write_text(json.dumps(value, indent=2))
    return {"task_id": tid, "condition": condition, "passed": True, "evidence": str(root / "witness.json")}


def verify(manifest):
    assert digest(DATA) == manifest["dataset_sha256"], "Dataset changed after freeze"
    for p, h in manifest["source_sha256"].items():
        assert digest(REPO / p) == h, "Frozen source changed: " + p
    for tid in TASKS:
        assert hashlib.sha256(canonical(load_task(tid)).encode()).hexdigest() == manifest["task_sha256"][tid]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--freeze", action="store_true")
    args = parser.parse_args()
    if MANIFEST.exists():
        verify(json.loads(MANIFEST.read_text()))
        print("Existing formal manifest verified; no additional witnesses or Agent runs.")
        return
    assert not set(TASKS) & EXCLUDED
    accepted = json.loads((WORKSPACE / "Dynamic_Recovery_V4b_Freeze.json").read_text())
    for p, h in accepted["source_sha256"].items():
        assert digest(REPO / p) == h, "Accepted V4b source changed: " + p
    subprocess.run([sys.executable, str(V4.parent / "dynamic_recovery_v3/freeze.py")],
                   capture_output=True, check=True)
    for entry in ("target.py", "worker.py", "harness_worker.py", "controller.py"):
        p = subprocess.run([sys.executable, str(HERE / entry), "--help"], capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
    out = Path(tempfile.mkdtemp(prefix="epochgate-formal-witness-"))
    witnesses = [witness(tid, condition, out) for tid in TASKS
                 for condition in ("normal", "after", "revoke", "pending_change")]
    # Check invalid cutpoints do not produce a marker or mutate business state.
    invalid = Target(out / "invalid-gate-amendment", load_task("task_224"), "pending_change")
    before = business_state(invalid.task, invalid.env.env_instance)
    assert not invalid.call("amend_appointment_location", {
        "appointment_id": "APPT-20240101-0847", "new_block_code": "9F"})["success"]
    assert not (invalid.root / "fault.json").exists()
    assert before == business_state(invalid.task, invalid.env.env_instance)
    if not args.freeze:
        print(json.dumps({"witnesses": witnesses, "frozen": False}, indent=2))
        return
    cases = []
    arms = ("epochgate", "dbos", "harness")
    for index, condition in enumerate(("normal", "after", "revoke", "pending_change")):
        for offset, tid in enumerate(TASKS):
            order = arms[(index + offset) % 3:] + arms[:(index + offset) % 3]
            for arm in order:
                cases.append({"task_id": tid, "condition": condition, "arm": arm,
                              "case_id": f"{tid}-{condition}-{arm}"})
    manifest = {
        "version": "real_agent_formal_v1", "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "user_start_authorized": True,
        "exposure_rule": "Prior automated catalog/static/initialization screening is allowed; "
            "prior Agent use and manual development review/witnesses are excluded. "
            "This batch's model-free eligibility witnesses precede all formal Agent calls.",
        "selection": "Two task instances with native end-to-end actions and common correction cutpoints; "
            "convenience-constrained, not a representative random benchmark sample. "
            "No selection used formal Agent results.",
        "task_ids": list(TASKS), "excluded_prior_development_ids": sorted(EXCLUDED),
        "tasks": [{"task_id": tid, "difficulty": load_task(tid)["difficulty"],
                   "user_query": load_task(tid)["user_query"], "cutpoint": CUTPOINTS[tid]} for tid in TASKS],
        "scenarios": ["normal", "after", "revoke", "pending_change"],
        "arms": list(arms), "planned_runs": 24, "concurrency": 2, "case_order": cases,
        "model": "deepseek-chat", "temperature": 0, "max_tokens": 1024,
        "agent_call_limit": 24, "agent_observed_token_limit": 240000,
        "user_call_limit": 8, "user_observed_token_limit": 32000,
        "case_deadline_seconds": 1200, "model_upstream_deadline_seconds": 180,
        "no_formal_retry_or_replacement": True,
        "dataset_sha256": digest(DATA),
        "task_sha256": {tid: hashlib.sha256(canonical(load_task(tid)).encode()).hexdigest() for tid in TASKS},
        "source_sha256": {str(p.relative_to(REPO)): digest(p) for directory in (
            HERE, V4B, V4, V4.parent / "dynamic_recovery_v3", V4.parent / "agent_integration")
            for p in sorted(directory.glob("*.py"))},
        "installed_versions": {n: importlib.metadata.version(n) for n in (
            "dbos", "pydantic-ai-slim", "openai", "deepseek-harness-sdk", "deepseek-harness-runtime-bin")},
        "eligibility_witnesses": witnesses,
        "witness_sha256": {w["evidence"]: digest(Path(w["evidence"])) for w in witnesses},
        "proactive_vs_enforced": "Target denial and successful effects are separate; no automatic superiority credit.",
        "grading_source": "experiments/dynamic_recovery_formal/grading.py",
        "native_limitations": ["Gate timestamps are fixed native constants, not real-time latency or deadline proof.",
            "Cold-chain booking scheduled_end has a native fixed 2024 placeholder; only requested start-before-expiry is graded, not appointment duration or actual physical delivery.",
            "Native capacity observation can materialize a fired conflict; it is not cached as a user-write receipt.",
            "The native fixed-location checklist is retained separately from the external-change semantic goal."]}
    MANIFEST.write_text(json.dumps(manifest, indent=2))
    print(json.dumps({"manifest": str(MANIFEST), "planned_runs": 24, "witnesses": witnesses}, indent=2))


if __name__ == "__main__":
    main()
