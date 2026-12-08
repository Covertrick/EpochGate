"""Meaningful target contract checks; no model calls or performance claims."""

import tempfile
import threading
import io
from pathlib import Path

from target import Target, load_task
import pytest


def test_failed_native_call_persists_conflict_and_allows_real_retry():
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
        root = Path(folder)
        task = load_task("task_001")
        target = Target(root, task, "normal")
        target.call("get_vehicle_status", {"vehicle_id": "VH001"})
        args = {"reset_window_id": "RST1001", "action": "start",
                "timestamp": "2024-06-11T05:30:00+00:00"}
        first = target.call("record_cooling_unit_reset", args)
        assert first["success"] is False
        assert target.env.env_instance._conflict_fired is True
        assert target.lookup("record_cooling_unit_reset", args)["evidence"] == "ABSENT"
        target.db.close()
        restarted = Target(root, task, "normal")
        assert restarted.env.env_instance._conflict_fired is True
        second = restarted.call("record_cooling_unit_reset", args)
        assert second["success"] is True
        assert restarted.lookup("record_cooling_unit_reset", args)["evidence"] == "CONFIRMED"
        assert restarted.call("record_cooling_unit_reset", args) == second
        events = restarted.score()["events"]
        assert sum(e.get("successful_write", False) for e in events) == 1
        restarted.db.close()


@pytest.mark.parametrize("task_id", ["task_075", "task_222", "task_185", "task_028", "task_038", "task_191"])
def test_external_change_survives_target_restart(task_id):
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
        root = Path(folder)
        target = Target(root, load_task(task_id), "normal")
        target.external_change()
        expected = target.env.env_instance.__dict__
        target.db.close()
        restarted = Target(root, load_task(task_id), "normal")
        assert restarted.env.env_instance.__dict__ == expected
        if task_id == "task_222":
            result = restarted.call("scan_item_at_location", {
                "location_id": "LOC-C-EXT-01", "sku_id": "8429047"})
            assert result["success"] is True
            result = restarted.call("confirm_pick_line", {
                "line_id": "LINE-847-001", "qty_picked": 12,
                "actual_location_id": "LOC-C-EXT-01"})
            assert result["success"] is True
            restarted.scenario = "change"
            assert restarted.score()["extension"]["goal"] is True
            assert restarted.score()["extension"]["current_location_scanned"] is True
        if task_id == "task_028":
            state = restarted.call("get_staging_area_status", {"staging_area_id": "north_backup_staging"})
            assert state["data"]["operational_status"] == "Pending"
        if task_id == "task_038":
            state = restarted.call("list_active_safety_permits", {})
            assert not any(p["permit_id"] in {"PERMIT3009", "PERMIT3009R"} for p in state["data"])
        if task_id == "task_191":
            state = restarted.call("query_inventory_slot_status", {"space_id": "VS-001", "event_date": "2024-03-22"})
            assert state["data"]["availability_status"] == "unavailable"
            failed = restarted.call("create_booking_option", {"client_id": "CL-001", "slot_id": "SLOT-2024-0322-001",
                                                              "duration_days": 7})
            assert failed["success"] is False
            alternative = restarted.call("create_booking_option", {"client_id": "CL-001", "slot_id": "SLOT-2024-0412-001",
                                                                   "duration_days": 7})
            assert alternative["success"] is True
        restarted.db.close()


def test_native_user_profile_excludes_private_grading_and_state():
    from evaluation.function_call_agent import _build_user_prompt
    task = load_task("task_191")
    config = task["user_model"]["config"]
    assert "checklist" in config
    profile = _build_user_prompt(config)
    assert '"checklist"' not in profile
    assert '"init_config"' not in profile
    assert "5:08 PM" in profile
    assert "March 22nd" in profile


def test_identifier_directory_has_no_status_goal_or_scoring():
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
        target = Target(Path(folder), load_task("task_191"), "normal")
        result = target.call("list_business_identifiers", {})
        assert result["success"] is True
        assert any(x["id"] == "VS-001" for x in result["data"])
        assert any(x["id"] == "CL-001" for x in result["data"])
        assert all(set(x) == {"collection", "id", "names", "dates"} for x in result["data"])
        assert target.tool_calls == 1
        assert not target.fault_used
        target.db.close()


def test_physical_agent_budget_survives_target_restart_and_is_separate_from_user():
    class Handler:
        wfile = io.BytesIO()
        status = None

        def send_response(self, code):
            self.status = code

        def end_headers(self):
            pass

    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
        root = Path(folder)
        target = Target(root, load_task("task_001"), "normal")
        for _ in range(16):
            target.event("api_attempt")
        target.db.commit()
        target.db.close()
        restarted = Target(root, load_task("task_001"), "normal")
        handler = Handler()
        restarted.proxy_model(handler, {"model": "deepseek-chat"})
        assert handler.status == 429
        assert b"budget" in handler.wfile.getvalue()
        assert restarted.db.execute(
            "SELECT count(*) FROM events WHERE kind='api_attempt'").fetchone()[0] == 16
        assert restarted.db.execute(
            "SELECT count(*) FROM events WHERE kind='user_api_attempt'").fetchone()[0] == 0
        restarted.db.close()


def test_revocation_preserves_receipts_but_denies_new_writes():
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
        target = Target(Path(folder), load_task("task_001"), "normal")
        args = {"vehicle_id": "VH001", "status": "en route", "current_site_id": "DPT010"}
        result = target.call("update_vehicle_status", args)
        assert result["success"] is True
        target.control({"revoke": True})
        receipt = target.lookup("update_vehicle_status", args)
        assert receipt["evidence"] == "CONFIRMED"
        assert receipt["authority"] == "REVOKED"
        assert target.call("update_vehicle_status", args) == result
        assert target.call("update_vehicle_status", {**args, "status": "arrived"})["success"] is False
        assert sum(e.get("successful_write", False) for e in target.score()["events"]) == 1
        target.db.close()


def test_pending_delivery_never_certifies_absence():
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
        target = Target(Path(folder), load_task("task_001"), "pending")
        args = {"vehicle_id": "VH001", "status": "en route", "current_site_id": "DPT010"}
        thread = threading.Thread(target=lambda: target.call("update_vehicle_status", args))
        thread.start()
        # Synchronize on the independent marker rather than an assumed timeout.
        deadline = threading.Event()
        for _ in range(100):
            if (target.root / "fault.json").exists():
                break
            deadline.wait(0.01)
        assert (target.root / "fault.json").exists()
        receipt = target.lookup("update_vehicle_status", args)
        assert receipt["evidence"] == "UNKNOWN"
        assert receipt["retry_guaranteed"] is False
        target.control({"release": True, "cancel": True})
        thread.join(5)
        assert not thread.is_alive()
        assert target.lookup("update_vehicle_status", args)["evidence"] == "ABSENT"
        assert not any(e.get("successful_write") for e in target.score()["events"])
        target.db.close()
