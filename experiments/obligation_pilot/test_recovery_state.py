import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from live import ADD, Queue
from recovery_state import DurableGate, DurablePolicy, Unresolved
from recovery_experiment import active_cutpoints, expired_worker_lease, PLANS
from recovery_process import release_wait
from recovery_state import LeaseLost
from types import SimpleNamespace

PLAN = {"stages": [
    {"kind": "purchase", "phase": "stage_1", "items":
        {"5": {"quantity": 1, "gift_wrap_quantity": 0}}, "address_id": 3, "payment_card_id": 7},
    {"kind": "restore", "phase": "stage_2", "items":
        {"5": {"quantity": 1, "gift_wrap_quantity": 0}}}], "receipt_template": None}


class Fake:
    def __init__(self):
        self.cart, self.orders = [], []
        self.writes = []
        self.lose = None

    def call(self, tool, arguments=None, kind="host_read"):
        args = arguments or {}
        if tool == "amazon.show_cart":
            return {"cart_items": copy.deepcopy(self.cart)}
        if tool == "amazon.show_orders":
            page, n = args["page_index"], args["page_limit"]
            return copy.deepcopy(self.orders[page*n:(page+1)*n])
        if tool == "amazon.show_order":
            return copy.deepcopy(next(o for o in self.orders if o["order_id"] == args["order_id"]))
        self.writes.append((tool, args))
        if tool == ADD:
            self.cart = [{"product_id": 5, "quantity": args["quantity"], "gift_wrap_quantity": 0}]
            result = {"message": "added"}
        elif tool == "amazon.place_order":
            result = {"order_id": len(self.orders) + 1}
            self.orders.append({**result, **args, "order_items": [
                {"product_id": r["product_id"], "ordered_quantity": r["quantity"],
                 "gift_wrap_quantity": r["gift_wrap_quantity"]} for r in self.cart]})
            self.cart = []
        else:
            result = {"message": "ok"}
        if self.lose == tool:
            raise ConnectionResetError("injected response loss")
        return result


def gate_at_cart(root):
    native = Fake()
    gate = DurableGate(native, PLAN, root)
    native.cart = [{"product_id": 5, "quantity": 1, "gift_wrap_quantity": 0}]
    return native, gate


def takeover(root):
    with Queue(root / "ledger.sqlite").transaction() as db:
        db.execute("UPDATE jobs SET deadline=0")


def test_lost_order_public_reconciliation_does_not_rebuy(tmp_path):
    native, gate = gate_at_cart(tmp_path)
    gate.call_id = "checkout"
    native.lose = "amazon.place_order"
    with pytest.raises(ConnectionResetError):
        gate.execute("amazon.place_order", {"address_id": 3, "payment_card_id": 7})
    restored = DurableGate(native, PLAN, tmp_path)
    restored.recover()
    assert restored.index == 1 and len(restored.orders) == 1
    restored.call_id = "checkout"
    restored.execute("amazon.place_order", {"address_id": 3, "payment_card_id": 7})
    assert len(native.writes) == 1


@pytest.mark.parametrize("change", ["extra_order", "wrong_card", "no_order"])
def test_ambiguous_unknown_is_not_retried(tmp_path, change):
    native, gate = gate_at_cart(tmp_path)
    gate.call_id = "checkout"
    native.lose = "amazon.place_order"
    with pytest.raises(ConnectionResetError):
        gate.execute("amazon.place_order", {"address_id": 3, "payment_card_id": 7})
    if change == "extra_order":
        native.orders.append({**native.orders[0], "order_id": 2})
    elif change == "wrong_card":
        native.orders[0]["payment_card_id"] = 8
    else:
        native.orders.clear()
    restored = DurableGate(native, PLAN, tmp_path)
    with pytest.raises(Unresolved):
        restored.recover()
    assert restored.unknown and len(native.writes) == 1


def test_add_receipt_settles_ledger_after_worker_replacement(tmp_path):
    native = Fake()
    gate = DurableGate(native, PLAN, tmp_path)
    first = DurablePolicy(gate, tmp_path, "worker1")
    first.sync_phase()
    gate.call_id = "add"
    native.lose = ADD
    with pytest.raises(ConnectionResetError):
        first.add({"product_id": 5, "quantity": 1, "clear_cart_first": False},
                  "add", gate.state())
    takeover(tmp_path)
    resumed = DurableGate(native, PLAN, tmp_path)
    second = DurablePolicy(resumed, tmp_path, "worker2")
    resumed.recover()
    second.settle_recovered()
    assert second.ledger.view()["intents"][0]["status"] == "CONFIRMED"
    assert len(native.writes) == 1


def test_prepared_add_survives_before_dispatch_kill(tmp_path):
    native = Fake()
    def cut(*args):
        raise KeyboardInterrupt()
    gate = DurableGate(native, PLAN, tmp_path, cut=cut)
    policy = DurablePolicy(gate, tmp_path, "worker1")
    policy.sync_phase()
    gate.call_id = "add"
    with pytest.raises(KeyboardInterrupt):
        policy.add({"product_id": 5, "quantity": 1, "clear_cart_first": False}, "add", gate.state())
    assert native.writes == []
    takeover(tmp_path)
    resumed = DurableGate(native, PLAN, tmp_path)
    policy2 = DurablePolicy(resumed, tmp_path, "worker2")
    policy2.resume_prepared_add()
    policy2.settle_recovered()
    assert len(native.writes) == 1
    assert policy2.ledger.view()["intents"][0]["status"] == "CONFIRMED"


def test_confirmed_effect_is_recovered_before_ledger_resolution(tmp_path):
    native = Fake()
    gate = DurableGate(native, PLAN, tmp_path)
    policy = DurablePolicy(gate, tmp_path, "worker1")
    policy.sync_phase()
    gate.call_id = "add"
    original = policy.ledger.resolve
    policy.ledger.resolve = lambda *a, **kw: (_ for _ in ()).throw(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        policy.add({"product_id": 5, "quantity": 1, "clear_cart_first": False}, "add", gate.state())
    takeover(tmp_path)
    resumed = DurableGate(native, PLAN, tmp_path)
    second = DurablePolicy(resumed, tmp_path, "worker2")
    second.settle_recovered()
    assert second.ledger.view()["intents"][0]["status"] == "CONFIRMED"
    assert len(native.writes) == 1


def test_model_budget_and_cursor_not_reset(tmp_path):
    native, gate = gate_at_cart(tmp_path)
    gate.saved.update(turn=7, candidate_calls=19, cursor=3,
                      model_calls=7, proposal={"calls": [{"tool": ADD}]})
    gate.persist()
    resumed = DurableGate(native, PLAN, tmp_path)
    assert [resumed.saved[k] for k in ("turn", "candidate_calls", "cursor", "model_calls")] == [7, 19, 3, 7]


def test_active_lease_prevents_second_worker(tmp_path):
    native, gate = gate_at_cart(tmp_path)
    DurablePolicy(gate, tmp_path, "worker1")
    with pytest.raises(RuntimeError, match="fenced"):
        DurablePolicy(DurableGate(native, PLAN, tmp_path), tmp_path, "worker2")


def test_multi_page_public_enumeration(tmp_path):
    native, gate = gate_at_cart(tmp_path)
    native.orders = [{"order_id": n} for n in range(43)]
    assert len(gate.all_orders()) == 43


def test_receipt_refusal_retains_actionable_repair(tmp_path):
    native, gate = gate_at_cart(tmp_path)
    gate.plan["receipt_template"] = "~/bills/{order_id}.txt"
    gate.orders = [{"order_id": 9}]
    answer = gate.feedback("amazon.download_order_receipt", {}, gate.state(),
                           "RECEIPT_CONSTRAINT_MISMATCH")
    assert answer["expected_arguments"] == {
        "order_id": 9, "download_to_file_path": "~/bills/9.txt", "overwrite": False}


def test_repeated_commit_cuts_allow_either_order():
    plan = [dict(cut, id=i) for i, cut in enumerate(PLANS["repeated_kills"])]
    assert active_cutpoints("repeated_kills", plan, set()) == [plan[0]]
    assert active_cutpoints("repeated_kills", plan, {0}) == plan[1:]
    assert active_cutpoints("repeated_kills", plan, {0, 2}) == [plan[1]]


def test_only_matching_expired_owner_is_eligible_for_takeover(tmp_path):
    native, gate = gate_at_cart(tmp_path)
    policy = DurablePolicy(gate, tmp_path, "old")
    lease = policy.lease
    result = {"stop": "lease_lost", "pid": 317, "owner": "old",
              "epoch": lease["epoch"], "finished_at": lease["deadline"] - 1}
    assert expired_worker_lease(tmp_path, result, 317) is None
    result["finished_at"] = lease["deadline"] + 1
    assert expired_worker_lease(tmp_path, result, 318) is None
    assert expired_worker_lease(tmp_path, {**result, "epoch": lease["epoch"] - 1}, 317) is None
    assert expired_worker_lease(tmp_path, result, 317)["epoch"] == lease["epoch"]


def test_resume_after_release_revalidates_lease_before_clearing_wait(tmp_path, monkeypatch):
    import recovery_process

    native, gate = gate_at_cart(tmp_path)
    gate.index = 1
    wait = {"due": 1100, "label": "dependent_stage", "stage": 1}
    gate.saved["waiting"] = wait
    gate.persist()
    monkeypatch.setattr(recovery_process.time, "time", lambda: 1200)

    def reject():
        raise LeaseLost("expired while asleep")

    case = {"release_times": [1000, 1100]}
    with pytest.raises(LeaseLost):
        release_wait(gate, SimpleNamespace(heartbeat=reject), tmp_path, case, ADD)
    assert DurableGate(native, PLAN, tmp_path).saved["waiting"] == wait

    release_wait(gate, SimpleNamespace(heartbeat=lambda: None), tmp_path, case, ADD)
    assert "waiting" not in DurableGate(native, PLAN, tmp_path).saved
    assert json.loads((tmp_path / "waits.jsonl").read_text())["due"] == 1100
