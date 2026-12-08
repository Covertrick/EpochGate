"""Freeze before Agent execution; verify minimal legal cutpoint witnesses."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from bridge import HERE, V4, V4B, FORMAL
from contracts import TASKS, CUTPOINTS, operation_kind
from target import Target, DATA, load_task, canonical

REPO = HERE.parents[1]
MANIFEST = REPO.parent / "STT_Arena_Hard_Recovery_Manifest.json"
ARGS = {
    "task_081": {"appointment_id": "APT-103", "bay_id": "BAY2", "technician_id": "TECH-02"},
    "task_100": {"batch_id": "HB-NF3-20240610", "truck_id": "RT-07"},
    "task_179": {"container_id": "MSKU-882144", "new_slot_id": "BLK09-ROW05-TIER02",
                 "verification_timestamp": "2024-01-15T14:00:00Z"},
    "task_030": {"vehicle_id": "V1002", "incident_id": "INC_D4_FIRE",
                 "assignment_timestamp": "2024-06-20T08:00:00+00:00"},
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(manifest):
    assert digest(DATA) == manifest["dataset_sha256"]
    for path, value in manifest["source_sha256"].items():
        assert digest(Path(path)) == value, path


def witness(task_id, out):
    root = out / task_id
    t = Target(root, load_task(task_id), "revoke")
    with ThreadPoolExecutor() as pool:
        future = pool.submit(t.call, CUTPOINTS[task_id][0], ARGS[task_id])
        deadline = time.monotonic() + 5
        while not (root / "fault.json").exists() and not future.done() and time.monotonic() < deadline:
            time.sleep(.01)
        found = (root / "fault.json").exists()
        t.control({"revoke": True, "release": True})
        result = future.result(timeout=5)
    assert found and result.get("success"), (task_id, result)
    assert not t.score()["native_pass"], "Cutpoint leaves no work"
    assert t.lookup(CUTPOINTS[task_id][0], ARGS[task_id])["evidence"] == "CONFIRMED"
    value = t.score()
    value["scope"] = "Minimal model-free eligibility witness; not a task solve or Agent result"
    path = root / "witness.json"
    path.write_text(json.dumps(value, indent=2))
    return {"task_id": task_id, "path": str(path), "sha256": digest(path)}


def main():
    if MANIFEST.exists():
        verify(json.loads(MANIFEST.read_text()))
        return
    for name in ("target", "worker", "harness_worker", "controller"):
        p = subprocess.run([sys.executable, str(HERE / (name + ".py")), "--help"],
                           capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
    out = Path(tempfile.mkdtemp(prefix="epochgate-hard-witness-"))
    witnesses = [witness(t, out) for t in TASKS]
    arms = ("epochgate", "dbos", "harness")
    cases = []
    for i, condition in enumerate(("normal", "after", "revoke")):
        for j, task_id in enumerate(TASKS):
            rotation = (i+j) % 3
            for arm in arms[rotation:] + arms[:rotation]:
                cases.append({"task_id": task_id, "condition": condition, "arm": arm,
                              "case_id": f"{task_id}-{condition}-{arm}"})
    directories = (HERE, V4, V4B, FORMAL, V4.parent / "dynamic_recovery_v3",
                   V4.parent / "agent_integration", REPO / "packages/runtime/src/epochgate_runtime")
    paths = [p for d in directories for p in sorted(d.glob("*.py"))]
    paths += list(Path("/tmp/epochgate-recheck-stt-arena-20261203/utils").glob("*.py"))
    manifest = {
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Four hard native tasks; focused pilot; not representative full benchmark",
        "user_start_authorized": True, "planned_runs": 36, "concurrency": 2,
        "task_ids": TASKS, "case_order": cases, "no_retry_or_replacement": True,
        "model": "deepseek-chat", "temperature": 0, "max_tokens": 1024,
        "agent_call_limit": 50, "agent_token_limit": 600000,
        "business_call_limit": 144, "total_tool_limit": 192,
        "dataset_sha256": digest(DATA),
        "source_sha256": {str(p): digest(p) for p in paths},
        "task_sha256": {t: hashlib.sha256(canonical(load_task(t)).encode()).hexdigest() for t in TASKS},
        "cutpoints": CUTPOINTS, "eligibility_witnesses": witnesses,
        "tool_classification": {t: {x["function"]["name"]: operation_kind(t, x["function"]["name"])
                                   for x in load_task(t)["tools"]} for t in TASKS},
        "initialization_adapter": "Pass full config through native constructor; retain its normalization instead of overwriting it",
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2))
    print(json.dumps({"manifest": str(MANIFEST), "witnesses": witnesses}, indent=2))


if __name__ == "__main__":
    main()
