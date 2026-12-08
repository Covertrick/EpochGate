"""Native-environment mechanism tests; no real model is invoked."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import time

from contracts import operation_kind, BUSINESS_CALL_LIMIT, MODEL_CALL_LIMIT
from target import Target, load_task, effect_key, canonical, business_state


def target(tmp_path, task="task_001", scenario="normal"):
    return Target(tmp_path, load_task(task), scenario)


def test_pure_audit_remains_fresh_and_readable_after_revocation(tmp_path):
    t = target(tmp_path, "task_191", "revoke")
    args = {"entity_type": "BookingOption", "entity_id": "audit-regression",
            "start_time": "2024-01-01", "end_time": "2025-01-01"}
    t.env.env_instance._operation_log.append({"entity": "audit-regression", "timestamp": "2024-06-01", "value": 1})
    first = t.call("generate_audit_log_excerpt", args)
    assert not t.fault_used and not (tmp_path / "fault.json").exists()
    t.control({"revoke": True})
    t.env.env_instance._operation_log.append({"entity": "audit-regression", "timestamp": "2024-06-02", "value": 2})
    second = t.call("generate_audit_log_excerpt", args)
    assert len(first["data"]["log_entries"]) == 1
    assert len(second["data"]["log_entries"]) == 2
    assert t.db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 0


def test_argument_dependent_noop_does_not_trigger_crash(tmp_path):
    t = target(tmp_path, "task_038", "after")
    shift = next(iter(t.env.env_instance.shift_manifests))
    assert operation_kind("task_038", "update_shift_manifest", {"shift_id": shift}) == "READ"
    assert operation_kind("task_038", "update_shift_manifest", {"shift_id": shift, "assigned_personnel_ids": []}) == "WRITE"
    assert t.call("update_shift_manifest", {"shift_id": shift})["success"]
    assert not t.fault_used
    assert not (tmp_path / "fault.json").exists()


def test_same_value_write_not_substantive(tmp_path):
    t = target(tmp_path, scenario="after")
    item = t.env.env_instance.vehicles["VH001"]
    args = {"vehicle_id": "VH001", "status": item["status"], "current_site_id": item["current_site_id"]}
    assert t.call("update_vehicle_status", args)["success"]
    assert not t.fault_used


def test_internal_conflict_arming_not_substantive(tmp_path):
    t = target(tmp_path, scenario="after")
    assert t.call("get_vehicle_status", {"vehicle_id": "VH001"})["success"]
    assert t.env.env_instance._conflict_armed and not t.fault_used


def test_commit_retained_and_replay_allowed_under_revocation(tmp_path):
    t = target(tmp_path, scenario="revoke")
    args = {"vehicle_id": "VH001", "status": "in-transit", "current_site_id": "contract-test-site"}
    with ThreadPoolExecutor() as pool:
        future = pool.submit(t.call, "update_vehicle_status", args)
        deadline = time.monotonic() + 5
        while not (tmp_path / "fault.json").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert (tmp_path / "fault.json").exists()
        assert t.env.env_instance.vehicles["VH001"]["current_site_id"] == "contract-test-site"
        t.control({"revoke": True, "release": True})
        result = future.result(timeout=5)
    assert t.call("update_vehicle_status", args) == result
    denied = t.call("update_vehicle_status", {**args, "current_site_id": "other"})
    assert not denied["success"]
    assert t.env.env_instance.vehicles["VH001"]["current_site_id"] == "contract-test-site"


def test_failed_native_conflict_is_persisted_without_receipt(tmp_path):
    t = target(tmp_path)
    t.call("get_vehicle_status", {"vehicle_id": "VH001"})
    args = {"reset_window_id": "RST1001", "action": "start", "timestamp": "2024-06-12T10:00:00Z"}
    result = t.call("record_cooling_unit_reset", args)
    assert not result["success"]
    assert t.env.env_instance.cooling_unit_resets["RST1001"]["status"] == "delayed"
    assert t.lookup("record_cooling_unit_reset", args)["evidence"] == "ABSENT"
    t.db.close()
    again = target(tmp_path)
    assert again.env.env_instance.cooling_unit_resets["RST1001"]["status"] == "delayed"


def test_persistent_authority_and_tool_budgets(tmp_path):
    t = target(tmp_path)
    t.call("get_write_authority", {})
    t.call("recovery_lookup", {"tool_name": "update_vehicle_status", "arguments": {}})
    t.control({"revoke": True})
    t.tool_calls = BUSINESS_CALL_LIMIT
    t.persist_metadata()
    t.db.commit()
    t.db.close()
    again = target(tmp_path)
    assert not again.authorized and again.total_tool_calls == 2
    assert not again.call("get_vehicle_status", {"vehicle_id": "VH001"})["success"]
    assert again.score()["total_tool_requests"] == 3


def test_unknown_receipt_survives_restart_and_change(tmp_path):
    t = target(tmp_path, "task_096", "pending")
    args = {"protocol_id": "ap_002", "step_result": {}}
    key = effect_key("update_acceptance_protocol_step", args)
    t.pending.add(key)
    t.persist_metadata()
    t.db.commit()
    t.control({"business_change": True})
    t.db.close()
    again = target(tmp_path, "task_096", "pending")
    receipt = again.call("recovery_lookup", {"tool_name": "update_acceptance_protocol_step", "arguments": args})
    assert receipt["evidence"] == "UNKNOWN" and not receipt["retry_guaranteed"]
    assert again.env.env_instance.hardware_inventory["inv_txv_nl_ams"]["quantity_available"] == 0


def test_shared_public_constraints_apply_to_all_dispatch(tmp_path):
    t = target(tmp_path, "task_210")
    args = {"request_id": "HR-001", "officer_id": "JO-003", "session_id": "CS-2024-1105-AM",
            "scheduled_start_time": "2024-11-05T10:30:00Z", "duration_minutes": 30}
    before = canonical(business_state(t.task, t.env.env_instance))
    assert not t.call("commit_hearing_schedule", args)["success"]
    assert before == canonical(business_state(t.task, t.env.env_instance))
    args["officer_id"] = "JO-002"
    args["scheduled_start_time"] = "2024-11-05T09:45:00Z"
    assert not t.call("commit_hearing_schedule", args)["success"]  # Overlap.
    args["scheduled_start_time"] = "2024-11-05T10:30:00Z"
    assert t.call("commit_hearing_schedule", args)["success"]
    t.control({"business_change": True})
    assert not t.call("transition_request_status", {"request_id": "HR-001", "new_status": "Scheduled"})["success"]


def test_withdrawn_hardware_blocks_new_acceptance(tmp_path):
    t = target(tmp_path, "task_096")
    t.control({"business_change": True})
    assert not t.call("update_acceptance_protocol_step", {"protocol_id": "ap_002", "step_result": {}})["success"]
    assert t.env.env_instance.acceptance_protocols["ap_002"]["current_step_index"] == 0


def test_native_heldout_reachability_witnesses(tmp_path):
    # These native API witnesses inspect reachability, not Agent ability.
    court = target(tmp_path / "court", "task_210")
    assert court.call("commit_hearing_schedule", {
        "request_id": "HR-001", "officer_id": "JO-002", "session_id": "CS-2024-1105-AM",
        "scheduled_start_time": "2024-11-05T10:30:00Z", "duration_minutes": 30})["success"]
    assert court.call("transition_request_status", {"request_id": "HR-001", "new_status": "Scheduled"})["success"]
    assert court.score()["native_pass"]
    network = target(tmp_path / "network", "task_096")
    assert network.call("schedule_joint_noc_handoff", {
        "initiating_noc_id": "noc_fr_paris", "receiving_noc_id": "noc_nl_amsterdam",
        "circuit_id": "fc_100g_frparis_nlams", "schedule_window_id": "sw_004"})["success"]
    assert network.call("update_acceptance_protocol_step", {"protocol_id": "ap_002", "step_result": {}})["success"]
    assert network.score()["native_pass"]


def test_persistent_model_budget_denial_without_api_call(tmp_path):
    t = target(tmp_path)
    for _ in range(MODEL_CALL_LIMIT):
        t.event("api_attempt", model="budget-contract-test")
    t.db.commit()
    t.db.close()
    t = target(tmp_path)

    class Handler:
        import io
        wfile = io.BytesIO()
        status = None
        def send_response(self, status):
            self.status = status
        def end_headers(self):
            pass

    handler = Handler()
    t.proxy_model(handler, {"model": "deepseek-chat"})
    assert handler.status == 429
    assert t.db.execute("SELECT count(*) FROM events WHERE kind='api_attempt'").fetchone()[0] == MODEL_CALL_LIMIT


def test_pending_request_rechecks_authority_before_execution(tmp_path):
    t = target(tmp_path, scenario="pending")
    args = {"vehicle_id": "VH001", "status": "in-transit", "current_site_id": "must-not-commit"}
    with ThreadPoolExecutor() as pool:
        future = pool.submit(t.call, "update_vehicle_status", args)
        deadline = time.monotonic() + 5
        while not (tmp_path / "fault.json").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert t.lookup("update_vehicle_status", args)["evidence"] == "UNKNOWN"
        t.control({"revoke": True, "release": True})
        assert not future.result(timeout=5)["success"]
    assert t.env.env_instance.vehicles["VH001"]["current_site_id"] != "must-not-commit"
