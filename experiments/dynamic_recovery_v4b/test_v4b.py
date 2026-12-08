"""Model-free evidence for the two shared benchmark rules."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest
from target import Target, load_task

AM = {"request_id": "HR-001", "officer_id": "JO-002", "session_id": "CS-2024-1105-AM",
      "scheduled_start_time": "2024-11-05T10:30:00Z", "duration_minutes": 30}
PM = {**AM, "session_id": "CS-2024-1105-PM", "scheduled_start_time": "2024-11-05T13:30:00Z"}
COMMIT = "commit_hearing_schedule"


def marker(root):
    deadline = time.monotonic() + 5
    while not (root / "fault.json").exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert (root / "fault.json").exists()


@pytest.mark.parametrize("args", [
    {**PM, "scheduled_start_time": "2024-11-05T13:00:00Z"},
    {**PM, "scheduled_start_time": "2024-11-05T17:00:00Z"},
    {**PM, "officer_id": "JO-NOT-FOUND"},
])
def test_invalid_call_returns_error_without_fault_or_mutation(tmp_path, args):
    target = Target(tmp_path, load_task("task_210"), "pending_change")
    state = deepcopy(target.score()["final_business_state"])
    assert not target.call(COMMIT, args)["success"]
    assert not target.fault_used and not (tmp_path / "fault.json").exists()
    assert target.score()["final_business_state"] == state


def test_variants_are_fenced_and_wait_returns_absent_only_after_resolution(tmp_path):
    target = Target(tmp_path, load_task("task_210"), "pending_change")
    with ThreadPoolExecutor() as pool:
        original = pool.submit(target.call, COMMIT, AM)
        marker(tmp_path)
        target.control({"business_change": True})
        assert target.call(COMMIT, PM)["evidence"] == "UNKNOWN"
        assert target.lookup(COMMIT, PM)["evidence"] == "UNKNOWN"
        wait = pool.submit(target.call, "recovery_lookup", {
            "tool_name": COMMIT, "arguments": AM, "wait_for_resolution": True})
        time.sleep(0.1)
        assert not wait.done()
        assert not target.env.env_instance.hearing_schedules.get("HS-009")
        target.control({"cancel": True, "release": True})
        assert not original.result(timeout=5)["success"]
        assert wait.result(timeout=5)["evidence"] == "ABSENT"
    assert target.call(COMMIT, PM)["success"]
    events = target.score()["events"]
    absence = next(e["time"] for e in events if e["kind"] == "certified_absence")
    success = next(e["time"] for e in events if e.get("successful_write"))
    assert success > absence


def test_wait_returns_confirmed_when_original_commits(tmp_path):
    target = Target(tmp_path, load_task("task_210"), "before")
    with ThreadPoolExecutor() as pool:
        original = pool.submit(target.call, COMMIT, AM)
        marker(tmp_path)
        wait = pool.submit(target.call, "recovery_lookup", {
            "tool_name": COMMIT, "arguments": AM, "wait_for_resolution": True})
        time.sleep(0.1)
        assert not wait.done()
        target.control({"release": True})
        assert original.result(timeout=5)["success"]
        assert wait.result(timeout=5)["evidence"] == "CONFIRMED"


def test_mcp_exposes_the_shared_wait_schema():
    result = subprocess.run([sys.executable, str(Path(__file__).with_name("mcp_server.py")),
                            "--task", "task_210", "--url", "http://127.0.0.1:1"],
        input=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n",
        text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    spec = next(t for t in json.loads(result.stdout)["result"]["tools"]
                if t["name"] == "recovery_lookup")
    assert spec["inputSchema"]["properties"]["wait_for_resolution"]["type"] == "boolean"


@pytest.mark.parametrize("entry", ["controller.py", "worker.py", "harness_worker.py", "target.py"])
def test_executable_adapter_imports(entry):
    result = subprocess.run([sys.executable, str(Path(__file__).with_name(entry)), "--help"],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
