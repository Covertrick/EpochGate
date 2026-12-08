"""Regression checks for public-contract feedback; no language model is called."""
import copy
import json
import sys
import types
from pathlib import Path

import pytest

import live
from test_live import PublicNative, plan


def address_gate():
    p = plan()
    p["stages"][0].pop("address_id")
    p["stages"][0]["address_fields"] = {
        "name": "parents", "street_address": "1 Test Street", "city": "Seattle",
        "state": "Washington", "country": "United States", "zip_code": 29793}
    return live.Gate(PublicNative(), p)


def test_canonical_zip_keeps_same_authorized_address():
    gate = address_gate()
    args = dict(gate.stage["address_fields"], zip_code="29793")
    assert gate.check("amazon.add_address", args, gate.state()) is None
    assert live.normalize_arguments("amazon.add_address", args)["zip_code"] == 29793
    assert args["zip_code"] == "29793"


@pytest.mark.parametrize("postal", ["029793", "02979", "29794", "29793.0", " 29793", True, 29793.0, None])
def test_non_equivalent_zip_is_not_silently_approved(postal):
    gate = address_gate()
    args = dict(gate.stage["address_fields"], zip_code=postal)
    assert gate.check("amazon.add_address", args, gate.state()) == "ADDRESS_NOT_AUTHORIZED"


def test_wrong_destination_remains_blocked_after_zip_normalization():
    gate = address_gate()
    args = dict(gate.stage["address_fields"], city="Boston", zip_code="29793")
    reason = gate.check("amazon.add_address", args, gate.state())
    answer = gate.feedback("amazon.add_address", args, gate.state(), reason)
    assert set(answer["field_differences"]) == {"city"}
    assert not gate.native.calls


def test_extra_address_fields_are_not_discarded():
    gate = address_gate()
    args = dict(gate.stage["address_fields"], extra="unexpected")
    assert gate.check("amazon.add_address", args, gate.state()) == "ADDRESS_NOT_AUTHORIZED"


def test_cart_feedback_lists_exact_deltas_without_writes():
    gate = live.Gate(PublicNative(), plan())
    gate.native.cart["cart_items"] = [
        {"product_id": 7, "quantity": 1, "gift_wrap_quantity": 0},
        {"product_id": 99, "quantity": 3, "gift_wrap_quantity": 0}]
    cart = gate.state()
    args = {"address_id": 1, "payment_card_id": 2}
    reason = gate.check("amazon.place_order", args, cart)
    answer = gate.feedback("amazon.place_order", args, cart, reason)
    deltas = {r["product_id"]: r for r in answer["cart_differences"]}
    assert deltas["7"]["required"]["quantity"] == 2
    assert deltas["99"]["required"]["quantity"] == 0
    assert answer["remaining_stage_count"] == 2
    assert answer["dispatch_occurred"] is False
    assert gate.native.calls == []


def test_unknown_effect_cannot_be_repaired_by_new_purchase():
    gate = live.Gate(PublicNative(), plan())
    gate.unknown = True
    reason = gate.check("amazon.place_order", {}, gate.state())
    answer = gate.feedback("amazon.place_order", {}, gate.state(), reason)
    assert reason == "UNRESOLVED_COMPOUND_EFFECT"
    assert "cart_differences" not in answer
    assert "Reconcile" in answer["repair_hint"]


def test_factored_history_preserves_order_and_repeated_occurrences():
    rows = [{"arguments": {"quantity": 1}}, {"arguments": {"quantity": 2}},
            {"arguments": {"quantity": 1}}]
    encoded = live.encode_records(rows)
    restored = [encoded["entries"][i] for i in encoded["sequence"]]
    assert restored == rows
    assert len(encoded["entries"]) == 2


def test_slim_history_keeps_receipts_and_refusal_evidence():
    rows = [{"tool": "x", "answer": {"status": "CONFIRMED",
             "result": {"order_id": 7, "message": "ok"}}},
            {"tool": "y", "answer": {"status": "NOT_DISPATCHED", "reason": "blocked",
                                    "cart_differences": [{"product_id": "7"}]}}]
    result = live.inference_history(rows)
    assert result[0]["answer"]["result"] == {"order_id": 7}
    assert result[1] == rows[1]
    assert rows[0]["answer"]["result"]["message"] == "ok"


def test_remaining_work_is_active_phase_only_and_preserves_restore_goal():
    gate = live.Gate(PublicNative(), plan())
    cart = {"cart_items": [{"product_id": 7, "quantity": 2, "gift_wrap_quantity": 0}]}
    snapshot = copy.deepcopy(gate.plan)
    assert gate.remaining_work(cart)["cart_differences"] == []
    assert gate.remaining_work(cart)["purchase_still_required"] is True
    gate.index = 1  # Only a confirmed purchase is allowed to do this in the loop.
    delta = gate.remaining_work({"cart_items": []})["cart_differences"]
    assert delta[0]["required"]["quantity"] == 1
    assert gate.plan == snapshot
    assert gate.native.calls == []


@pytest.mark.parametrize("field,value", [("address_id", 99), ("payment_card_id", 99)])
def test_feedback_does_not_approve_wrong_checkout_destination_or_card(field, value):
    gate = live.Gate(PublicNative(), plan())
    cart = {"cart_items": [{"product_id": 7, "quantity": 2, "gift_wrap_quantity": 0}]}
    args = {"address_id": 1, "payment_card_id": 2, field: value}
    reason = gate.check("amazon.place_order", args, cart)
    assert reason == "CHECKOUT_ADDRESS_OR_PAYMENT_MISMATCH"
    answer = gate.feedback("amazon.place_order", args, cart, reason)
    assert set(answer["field_differences"]) == {field}
    assert not gate.native.calls


def test_no_normalization_is_applied_to_another_tools_postal_field():
    args = {"zip_code": "29793"}
    assert live.normalize_arguments("other.create_address", args) == args


def test_rejected_done_returns_feedback_then_agent_can_continue(tmp_path, monkeypatch):
    """Exercise the actual loop with scripted model responses, not a model score."""
    class World:
        def __init__(self, *args, **kwargs):
            self.output_checkpoints_directory = tmp_path / "world"
            self.output_checkpoints_directory.mkdir()
            self.models = types.SimpleNamespace(close=lambda: None)
            self.task = types.SimpleNamespace(api_docs={})

        def _load_state(self, path):
            pass

        def _save_state(self, path):
            Path(path).mkdir()

        def save(self):
            pass

        def close(self):
            pass

    class Native(PublicNative):
        def __init__(self, world):
            super().__init__()
            self.log = []

    class Policy:
        decisions = []

        def __init__(self, *args):
            pass

        def sync_phase(self):
            pass

    class Client:
        events = []

        def __init__(self):
            self.payloads = []

        def complete(self, prompt, payload, **kwargs):
            self.payloads.append(copy.deepcopy(payload))
            if len(self.payloads) == 1:
                return json.dumps({"done": True})
            if len(self.payloads) == 2:
                assert payload["last_results"][-1]["answer"]["reason"] == "TASK_WORK_NOT_COMPLETE"
                return json.dumps({"calls": [{"tool": "amazon.show_cart", "arguments": {}}]})
            raise live.RunTokenLimit("Bound this regression example")

    monkeypatch.setitem(sys.modules, "appworld", types.SimpleNamespace(AppWorld=World))
    monkeypatch.setattr(live, "Native", Native)
    monkeypatch.setattr(live, "Policy", Policy)
    monkeypatch.setattr(live, "score", lambda *args: {"success": False, "num_tests": 1, "passes": []})
    checkpoint = tmp_path / "checkpoint"
    checkpoint.mkdir()
    p = plan()
    p["selection_requirements"] = []
    client = Client()
    row = live.run_one(
        {"slot": "mock", "task_id": "mock", "sources": {"task": "Buy two."}},
        "obligation_binding", p, {"current_datetime": {}, "products": [], "addresses": [],
                                 "payment_cards": [], "file_organization": None},
        checkpoint, {}, [], client, tmp_path, (lambda: 0,))
    assert row["rejected_completions"] == 1
    assert row["agent_calls"] == 2
    assert row["candidate_calls"] == 1
    assert row["stop"] == "token_limit"
