"""Qualification of shared authority and policy behavior, without model calls."""
import json
from pathlib import Path

from live import ADD, Gate, Policy, cart_map


class PublicNative:
    def __init__(self):
        self.cart = {"cart_items": []}
        self.calls = []

    def call(self, tool, args=None, kind=None):
        if tool == "amazon.show_cart":
            return json.loads(json.dumps(self.cart))
        self.calls.append((tool, args))
        if tool == ADD:
            row = next((r for r in self.cart["cart_items"]
                        if r["product_id"] == args["product_id"]), None)
            if row:
                row["quantity"] += args["quantity"]
            else:
                self.cart["cart_items"].append({"product_id": args["product_id"],
                    "quantity": args["quantity"], "gift_wrap_quantity": 0})
        return {"message": "ok"}


def plan():
    return {"stages": [
        {"phase": "purchase", "kind": "purchase", "items": {
            "7": {"quantity": 2, "gift_wrap_quantity": 0}},
         "address_id": 1, "payment_card_id": 2},
        {"phase": "restore", "kind": "restore", "items": {
            "7": {"quantity": 1, "gift_wrap_quantity": 0}}}],
        "receipt_template": None}


def policy(name, tmp_path, native=None, prefix=None):
    native = native or PublicNative()
    gate = Gate(native, plan())
    return Policy(name, gate, prefix or [], None, tmp_path, "qualification", "buy then restore")


def test_common_gate_does_not_solve_additive_residual():
    gate = Gate(PublicNative(), plan())
    assert gate.check(ADD, {"product_id": 7, "quantity": 3, "clear_cart_first": False},
                      gate.state()) is None
    assert gate.check("amazon.place_order", {"address_id": 1, "payment_card_id": 2},
                      gate.state()) == "CHECKOUT_CART_MUST_MATCH_FULL_AUTHORIZED_STAGE"


def test_binder_admits_identical_necessary_occurrences_and_rejects_excess(tmp_path):
    p = policy("obligation_binding", tmp_path)
    args = {"product_id": 7, "quantity": 1, "clear_cart_first": False}
    assert p.add(args, "first", p.gate.state())["status"] == "CONFIRMED"
    assert p.add(args, "second", p.gate.state())["status"] == "CONFIRMED"
    assert p.add(args, "third", p.gate.state())["status"] == "NOT_DISPATCHED"
    assert len(p.gate.native.calls) == 2


def test_exact_content_suppresses_a_necessary_identical_repeat(tmp_path):
    p = policy("exact_content", tmp_path)
    args = {"product_id": 7, "quantity": 1, "clear_cart_first": False}
    assert p.add(args, "first", p.gate.state())["status"] == "CONFIRMED"
    assert p.add(args, "second", p.gate.state())["status"] == "REPLAYED"
    assert cart_map(p.gate.state())["7"]["quantity"] == 1


def test_public_reset_and_new_phase_reopen_only_current_state_target(tmp_path):
    p = policy("obligation_binding", tmp_path)
    args = {"product_id": 7, "quantity": 1, "clear_cart_first": False}
    p.add(args, "first", p.gate.state())
    p.add(args, "second", p.gate.state())
    p.gate.native.cart["cart_items"] = []
    p.gate.index = 1  # Emulates a host-confirmed checkout receipt.
    p.sync_phase()
    assert p.add(args, "restore", p.gate.state())["status"] == "CONFIRMED"
    assert p.add(args, "excess", p.gate.state())["status"] == "NOT_DISPATCHED"


def test_effectful_get_receipt_is_write_and_requires_exact_path():
    gate = Gate(PublicNative(), plan())
    gate.plan["receipt_template"] = "~/bills/amazon/order_{order_id}.txt"
    gate.orders = [{"order_id": 9}]
    assert gate.check("amazon.download_order_receipt", {
        "order_id": 9, "download_to_file_path": "~/downloads/x.txt"}, gate.state()) == "RECEIPT_CONSTRAINT_MISMATCH"
    assert gate.check("amazon.download_order_receipt", {
        "order_id": 9, "download_to_file_path": "~/bills/amazon/order_9.txt",
        "overwrite": False}, gate.state()) is None


def test_common_gate_blocks_compound_clear_and_upward_set():
    native = PublicNative()
    native.cart["cart_items"] = [{"product_id": 7, "quantity": 1, "gift_wrap_quantity": 0}]
    gate = Gate(native, plan())
    assert gate.check(ADD, {"product_id": 7, "quantity": 1, "clear_cart_first": True},
                      gate.state()) == "COMPOUND_CLEAR_NOT_APPROVED"
    assert gate.check("amazon.update_product_quantity_in_cart", {"product_id": 7, "quantity": 2},
                      gate.state()) == "ONLY_DOWNWARD_QUANTITY_REPAIR_APPROVED"


def test_model_finalization_requires_completed_business_stages():
    gate = Gate(PublicNative(), plan())
    assert gate.check("supervisor.complete_task", {"answer": None}, gate.state()) == "TASK_WORK_NOT_COMPLETE"
    gate.index = 2
    assert gate.check("supervisor.complete_task", {"answer": None}, gate.state()) is None
    assert gate.check("supervisor.complete_task", {"answer": "made up"}, gate.state()) == "TASK_COMPLETION_ARGUMENT_MISMATCH"
