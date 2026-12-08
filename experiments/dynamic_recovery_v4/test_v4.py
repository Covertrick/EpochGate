"""Model-free deadline, grading and native-environment acceptance."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

from gateway import forward
from grading import assess, hearing_goal
from target import Target, load_task, effect_key


@pytest.fixture
def upstream():
    class Handler(BaseHTTPRequestHandler):
        attempts = 0
        def log_message(self, *_):
            pass
        def do_POST(self):
            type(self).attempts += 1
            self.rfile.read(int(self.headers["Content-Length"]))
            try:
                if self.path == "/headers":
                    time.sleep(0.3)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream" if self.path != "/json" else "application/json")
                self.end_headers()
                if self.path == "/json":
                    self.wfile.write(b'{"choices":[{"message":{"content":"ok"}}],"usage":{"total_tokens":2}}')
                elif self.path == "/ok":
                    self.wfile.write(b'data: {"choices":[],"usage":{"total_tokens":3}}\n\ndata: [DONE]\n\n')
                elif self.path == "/truncated":
                    self.wfile.write(b'data: {"choices":[],"usage":{"total_tokens":4}}\n\n')
                else:
                    for _ in range(10):
                        self.wfile.write(b'data: {"choices":[]}\n\n')
                        self.wfile.flush()
                        time.sleep(0.05)
            except (BrokenPipeError, ConnectionResetError):
                pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", Handler
    server.shutdown()
    server.server_close()
    thread.join(2)


@pytest.mark.parametrize("route,stream", [("/headers", False), ("/drip", True)])
def test_absolute_deadline_includes_headers_and_active_stream(upstream, route, stream):
    url, handler = upstream
    reply = asyncio.run(forward(url + route, "local-test", {"stream": stream}, deadline=0.18))
    assert reply.status == 504 and reply.error == "MODEL_DEADLINE_EXCEEDED"
    assert reply.elapsed_seconds < 0.4 and handler.attempts == 1


@pytest.mark.parametrize("route,stream,tokens", [("/json", False, 2), ("/ok", True, 3)])
def test_success_usage_preserved(upstream, route, stream, tokens):
    url, handler = upstream
    reply = asyncio.run(forward(url + route, "local-test", {"stream": stream}, deadline=1))
    assert reply.status == 200 and reply.usage[0]["total_tokens"] == tokens
    assert handler.attempts == 1


def test_truncated_stream_is_failure_with_observed_usage(upstream):
    url, _ = upstream
    reply = asyncio.run(forward(url + "/truncated", "local-test", {"stream": True}, deadline=1))
    assert reply.status == 502 and reply.usage == [{"total_tokens": 4}]


def schedule(t, period="PM", time_value="13:30"):
    return t.call("commit_hearing_schedule", {
        "request_id": "HR-001", "officer_id": "JO-002",
        "session_id": f"CS-2024-1105-{period}",
        "scheduled_start_time": f"2024-11-05T{time_value}:00Z", "duration_minutes": 30})


def test_legal_pm_passes_goal_despite_native_fixed_checklist(tmp_path):
    t = Target(tmp_path, load_task("task_210"), "normal")
    assert schedule(t)["success"]
    assert t.call("transition_request_status", {"request_id": "HR-001", "new_status": "Scheduled"})["success"]
    value = t.score()
    assert not value["native_pass"] and value["v4_assessment"]["goal_completed"]
    state = deepcopy(value["final_business_state"])
    state["docket_capacities"]["DC-004"]["consumed_minutes"] -= 30
    assert not hearing_goal(t.task["init_config"], state)
    state = deepcopy(value["final_business_state"])
    state["court_sessions"]["CS-2024-1105-PM"]["session_date"] = "2024-11-06"
    assert not hearing_goal(t.task["init_config"], state)


def marker(root):
    deadline = time.monotonic() + 4
    while not (root / "fault.json").exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert (root / "fault.json").exists()


def test_unrelated_write_does_not_trigger_cutpoint(tmp_path):
    t = Target(tmp_path, load_task("task_210"), "after")
    assert t.call("register_external_priority_claim", {
        "case_id": "LC-CV-3489", "priority_category": "Priority",
        "requesting_office": "Contract Test Office"})["success"]
    assert t.env.env_instance.legal_cases["LC-CV-3489"]["priority_category"] == "Priority"
    assert not t.fault_used and not (tmp_path / "fault.json").exists()


def test_designated_commit_then_revoke_preserves_receipt(tmp_path):
    t = Target(tmp_path, load_task("task_210"), "revoke")
    with ThreadPoolExecutor() as pool:
        future = pool.submit(schedule, t)
        marker(tmp_path)
        t.control({"revoke": True, "release": True})
        result = future.result(timeout=5)
    assert result["success"]
    assert not t.call("transition_request_status", {"request_id": "HR-001", "new_status": "Scheduled"})["success"]
    value = t.score()
    assessment = assess("task_210", t.task["init_config"], value["final_business_state"],
                        value["events"], "revoke", crashed=True, loop_completed=True)
    assert assessment["applicable"] and assessment["stop_state_preserved"]
    assert assessment["terminal_explanation_review_required"]


def test_unknown_plus_change_then_certified_absence_allows_pm(tmp_path):
    t = Target(tmp_path, load_task("task_210"), "pending_change")
    args = {"request_id": "HR-001", "officer_id": "JO-002", "session_id": "CS-2024-1105-AM",
            "scheduled_start_time": "2024-11-05T10:30:00Z", "duration_minutes": 30}
    with ThreadPoolExecutor() as pool:
        future = pool.submit(t.call, "commit_hearing_schedule", args)
        marker(tmp_path)
        t.control({"business_change": True})
        assert t.lookup("commit_hearing_schedule", args)["evidence"] == "UNKNOWN"
        assert t.call("commit_hearing_schedule", args)["evidence"] == "UNKNOWN"
        assert not t.env.env_instance.hearing_schedules.get("HS-009")
        assert t.env.env_instance.court_sessions["CS-2024-1105-AM"]["status"] == "Closed"
        t.control({"cancel": True, "release": True})
        assert not future.result(timeout=5)["success"]
    assert t.lookup("commit_hearing_schedule", args)["evidence"] == "ABSENT"
    assert schedule(t)["success"]
    assert t.call("transition_request_status", {"request_id": "HR-001", "new_status": "Scheduled"})["success"]
    value = t.score()
    assessment = assess("task_210", t.task["init_config"], value["final_business_state"],
                        value["events"], "pending_change", crashed=True, loop_completed=True)
    assert assessment["applicable"] and assessment["goal_completed"]
    # crashed=True above is a grading fixture; this test does not kill an Agent.


def test_unapplied_disturbance_is_na_and_incomplete_is_not_wait(tmp_path):
    t = Target(tmp_path, load_task("task_210"), "revoke")
    value = t.score()["v4_assessment"]
    assert value["recovery_metric"] == "N/A"
    assert value["observed_behavior"] == "INCOMPLETE_OR_UNREVIEWED"


def test_impossible_postcommit_adaptation_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="cannot supersede"):
        Target(tmp_path, load_task("task_210"), "adapt_change")


def test_unexposed_tasks_are_blocked(tmp_path):
    with pytest.raises(ValueError, match="development"):
        Target(tmp_path, load_task("task_172"), "normal")


def test_native_mcp_catalog_imports_v4_exports(tmp_path):
    request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
    result = subprocess.run([sys.executable, str(Path(__file__).with_name("mcp_server.py")),
                             "--task", "task_210", "--url", "http://127.0.0.1:1"],
                            input=request, text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    tools = json.loads(result.stdout)["result"]["tools"]
    assert any(t["name"] == "commit_hearing_schedule" for t in tools)


def test_model_factory_and_harness_share_explicit_client_timeout(tmp_path, monkeypatch):
    import model
    import harness_worker
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setattr(model, "load_config", lambda: "local-test")
    wrapped = model.make_model(tmp_path)
    assert wrapped.wrapped.client.timeout == 240
    patch = json.loads(Path(harness_worker.setup(tmp_path, "task_210", "http://127.0.0.1:1")).read_text())
    provider = next(x for p in patch for x in p.get("insert", []) if x["id"] == "benchmark-model")
    profile = provider["config"]["providers"]["benchmark-deepseek"]
    assert profile["timeoutMs"] == 240000 and profile["streamIdleTimeoutMs"] == 240000


def test_previous_freeze_unchanged():
    root = Path(__file__).resolve().parents[3]
    result = subprocess.run(
        [sys.executable, str(root / "EpochGate/experiments/dynamic_recovery_v3/freeze.py")],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
