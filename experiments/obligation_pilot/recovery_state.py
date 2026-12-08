"""Durable continuation for the reviewed AppWorld shopping adapter.

Public-state reconciliation assumes one writer and serial provider requests.
No provider idempotency key, hidden receipt oracle or cross-service transaction
is invented. Unestablished outcomes stop the run instead of being retried.
"""
import copy
import json
import os
from pathlib import Path
import time
import uuid

from live import (ADD, READS, Gate, Policy, cart_map, normalize_arguments,
                  Queue, Obligation, ObligationLedger, ToolContract,
                  ObligationAdapter, Receipt, digest)


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def append(path, value):
    with Path(path).open("a") as f:
        f.write(json.dumps({"time": time.time(), **value}, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


class Unresolved(RuntimeError):
    pass


class DurableGate(Gate):
    def __init__(self, native, plan, root, cut=None):
        self.root = Path(root)
        self.path = self.root / "worker_state.protected.json"
        self.cut = cut or (lambda *args: None)
        self.call_id = None
        self.binding = None
        if self.path.exists():
            self.saved = json.loads(self.path.read_text())
            super().__init__(native, self.saved["gate"]["plan"])
            for k, v in self.saved["gate"].items():
                setattr(self, k, v)
        else:
            super().__init__(native, copy.deepcopy(plan))
            self.saved = {"gate": {}, "pending": None, "operations": {},
                          "turn": 0, "candidate_calls": 0, "proposal": None,
                          "cursor": 0, "last": [], "model_calls": 0, "stop": None}
            self.persist()

    def persist(self):
        self.saved["gate"] = {k: getattr(self, k) for k in
                             ("plan", "index", "orders", "receipts", "unknown", "completed")}
        atomic(self.path, self.saved)

    def all_orders(self):
        result = []
        for page in range(1000):
            rows = self.native.call("amazon.show_orders", {"page_index": page, "page_limit": 20})
            if not isinstance(rows, list):
                raise Unresolved("Order enumeration did not return a list")
            result.extend(rows)
            if len(rows) < 20:
                ids = [r["order_id"] for r in result]
                if len(set(ids)) != len(ids):
                    raise Unresolved("Order pagination repeated an identifier")
                return result
        raise Unresolved("Order enumeration did not terminate")

    def finish_restore(self, cart):
        super().finish_restore(cart)
        self.persist()

    def feedback(self, tool, args, cart, reason):
        answer = super().feedback(tool, args, cart, reason)
        # Preserve the receipt repair feedback supplied by the original runner.
        if reason == "RECEIPT_CONSTRAINT_MISMATCH" and self.orders:
            answer["expected_arguments"] = {
                "order_id": self.orders[0]["order_id"],
                "download_to_file_path": self.plan["receipt_template"].format(
                    order_id=self.orders[0]["order_id"]), "overwrite": False}
        return answer

    def apply_result(self, pending, result):
        """Persist progress and the recovered receipt in one atomic file replace."""
        tool = pending["tool"]
        if tool == "amazon.place_order":
            detail = self.native.call("amazon.show_order", {"order_id": result["order_id"]})
            if not self.order_matches(detail, pending):
                raise Unresolved("Returned order does not match the prepared checkout")
            self.orders.append({"order_id": result["order_id"], "public_detail": detail,
                                "phase": self.stage["phase"]})
            self.index += 1
        elif tool == "amazon.add_address":
            self.stage["address_id"] = result["address_id"]
        elif tool == "amazon.download_order_receipt":
            self.receipts.append(result)
        elif tool == "supervisor.complete_task":
            self.completed = True
        self.unknown = False
        self.saved["operations"][pending["call_id"]] = {**pending, "result": result,
                                                       "status": "CONFIRMED"}
        self.saved["pending"] = None
        self.persist()

    @staticmethod
    def order_matches(order, pending):
        args = pending["args"]
        return (order["address_id"] == args["address_id"]
                and order["payment_card_id"] == args["payment_card_id"]
                and {str(r["product_id"]): {"quantity": r["ordered_quantity"],
                     "gift_wrap_quantity": r["gift_wrap_quantity"]}
                     for r in order["order_items"]} == pending["before_cart"])

    def recover(self):
        p = self.saved["pending"]
        if p is None or p["status"] == "PREPARED":
            return  # PREPARED is durable proof that this worker never sent it.
        if p["status"] == "RECEIVED":
            self.apply_result(p, p["result"])
            return
        tool, args = p["tool"], p["args"]
        result = None
        if tool == "amazon.place_order":
            new = [r for r in self.all_orders() if r["order_id"] not in p["before_order_ids"]]
            if len(new) == 1 and self.order_matches(new[0], p):
                result = {"order_id": new[0]["order_id"],
                          "evidence": "public order set difference and exact checkout fields"}
        elif tool == ADD:
            current = cart_map(self.state())
            expected = copy.deepcopy(p["before_cart"])
            item = expected.setdefault(str(args["product_id"]),
                                       {"quantity": 0, "gift_wrap_quantity": 0})
            item["quantity"] += args["quantity"]
            if current == expected:
                result = {"evidence": "exact public cart delta under sole-writer assumption"}
        elif tool == "amazon.add_address":
            new = [r for r in self.native.call("amazon.show_addresses")
                   if r["address_id"] not in p["before_address_ids"]]
            if len(new) == 1 and all(new[0].get(k) == v for k, v in args.items()):
                result = {"address_id": new[0]["address_id"],
                          "evidence": "public address set difference and exact fields"}
        # Other unknown tools deliberately remain unresolved; no blind resend.
        if result is None:
            self.unknown = True
            self.persist()
            raise Unresolved("Public state did not establish the pending operation: " + tool)
        append(self.root / "reconciliations.protected.jsonl",
               {"call_id": p["call_id"], "tool": tool, "basis": result})
        self.apply_result(p, result)

    def execute(self, tool, args, kind="agent_effect"):
        args = normalize_arguments(tool, args)
        if tool in READS:
            return self.native.call(tool, args, kind)
        if not self.call_id:
            raise ValueError("Every write requires a persisted model call identifier")
        old = self.saved["operations"].get(self.call_id)
        if old:
            if (old["tool"], old["args"]) != (tool, args):
                raise ValueError("Operation identity reused with changed arguments")
            return old["result"]
        p = self.saved["pending"]
        if p is None:
            p = {"call_id": self.call_id, "tool": tool, "args": args,
                 "before_cart": cart_map(self.state()), "binding": self.binding,
                 "status": "PREPARED", "stage_index": self.index}
            if tool == "amazon.place_order":
                p["before_order_ids"] = [r["order_id"] for r in self.all_orders()]
            if tool == "amazon.add_address":
                p["before_address_ids"] = [r["address_id"] for r in
                                           self.native.call("amazon.show_addresses")]
            self.saved["pending"] = p
            self.persist()
        if (p["call_id"], p["tool"], p["args"], p["status"]) != (
                self.call_id, tool, args, "PREPARED"):
            raise Unresolved("A prior request needs reconciliation before dispatch")
        self.cut("before_dispatch", tool)
        p["status"] = "SENT"
        self.persist()
        result = self.native.call(tool, args, kind)
        p.update(status="RECEIVED", result=result)
        self.persist()
        self.apply_result(p, result)
        return result


class LeaseLost(RuntimeError):
    """Stop using this epoch; a controller may replace the exited worker."""


class DurablePolicy(Policy):
    def __init__(self, gate, root, worker, *, lease_ttl=300):
        self.name, self.gate = "obligation_binding", gate
        self.decisions = []
        self.lease_ttl = lease_ttl
        queue = Queue(Path(root) / "ledger.sqlite")
        job = queue.submit({"contract_digest": digest(gate.saved.get("initial_plan", gate.plan))},
                           "continuation")
        lease = queue.claim(worker, lease_ttl)
        if lease is None:
            raise RuntimeError("Prior worker has not been fenced by the controller")
        self.worker, self.queue, self.lease = worker, queue, lease
        obligations = [
            Obligation(s["phase"] + ":" + pid, "amazon.cart.add", {"product": pid},
                       "state_target", target["quantity"], "public-task", phase=s["phase"])
            for s in gate.plan["stages"] for pid, target in s["items"].items()]
        tool = ToolContract(ADD, "amazon.cart.add", {"product": "product_id"}, "quantity",
                            fixed_effect_arguments={"clear_cart_first": False},
                            footprint_complete=True, source_ref="native-amazon-add-v0.2",
                            resource_encodings={"product": "integer"})
        self.ledger = ObligationLedger(queue, job, lease["epoch"], worker, obligations, [tool])
        phases = self.ledger.view()["phases"]
        self.active = next((p["phase"] for p in phases if p["status"] == "ACTIVE"), None)
        self.adapter = ObligationAdapter(self.ledger, dispatch=self.dispatch, observe=self.observe)

    def heartbeat(self):
        if not self.queue.heartbeat("continuation", self.lease["epoch"], self.worker, self.lease_ttl):
            raise LeaseLost("Worker lease lost")

    def settle_recovered(self):
        for intent in self.ledger.view()["intents"]:
            if intent["status"] != "UNKNOWN":
                continue
            operations = self.gate.saved["operations"].values()
            matched = next((p for p in operations if (p.get("binding") or {}).get("operation_id")
                            == intent["operation"]), None)
            if matched:
                self.ledger.resolve(intent["operation"], status="CONFIRMED",
                                    payload_digest=digest([intent["tool"], json.loads(intent["arguments"])]),
                                    evidence_id="durable-recovery-" + uuid.uuid4().hex,
                                    attempt=intent["attempt"], result=matched["result"])
        self.sync_phase()

    def dispatch(self, tool, args, context):
        self.gate.binding = context
        try:
            result = self.gate.execute(tool, args)
        finally:
            self.gate.binding = None
        return Receipt(context["operation_id"], context["payload_digest"], "CONFIRMED",
                       "native-response-" + uuid.uuid4().hex, context["attempt"], result)

    def resume_prepared_add(self):
        p = self.gate.saved["pending"]
        if p and p["status"] == "PREPARED" and p["binding"]:
            self.gate.call_id = p["call_id"]
            result = self.gate.execute(p["tool"], p["args"])
            self.ledger.resolve(p["binding"]["operation_id"], status="CONFIRMED",
                                payload_digest=p["binding"]["payload_digest"],
                                evidence_id="prepared-resume-" + uuid.uuid4().hex,
                                attempt=p["binding"]["attempt"], result=result)
