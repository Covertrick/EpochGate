"""Durable evidence-to-dispatch adapter over the existing operation journal.

This guards the next candidate, including tools queued in a saved model response.
It does not infer a DAG, invent alternatives, or implement baseline recovery.
"""
from dataclasses import asdict
from functools import wraps
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_integration"))
from epochgate_agent import Journal
from epochgate_runtime.agent_decision import Action, EvidencePolicy, Observation
from contracts import logical_request, operation_kind
from evidence import inspection_cost, operation_key
from target import rpc

MAX_REFRESH_ATTEMPTS = 2
MAX_LOOKUPS_PER_CANDIDATE = 2


class EvidenceJournal(Journal):
    def __init__(self, root, queue, lease, url, task_id):
        super().__init__(root, queue, lease)
        self.url, self.task_id = url, task_id
        self.policy = EvidencePolicy()
        rows = self.rows()
        if rows and not any(r["kind"] == "evidence_adapter_started" for r in rows):
            raise ValueError("Use a new case directory; frozen journals cannot be migrated in place.")
        if not rows:
            self.record({"kind": "evidence_adapter_started", "adapter_version": "evidence-recovery-v1",
                         "task_id": task_id, "coverage": "Reviewed next-action contracts only"})

    def rows(self):
        return self.queue.get("real-agent")["decisions"]

    def record(self, data, finish=None):
        if data["kind"] == "agent_result":
            super().record({"kind": "final_response_claim",
                            "reply": data["result"].get("reply"),
                            "verified": False,
                            "note": "Requires independent state and explanation review."})
        super().record(data, finish)

    def io(self, slot, name, arguments):
        self.check()
        self.record({"kind": "evidence_io_intent", "slot": slot,
                     "tool_name": name, "arguments": arguments})
        result = rpc(self.url, "/call", {"name": name, "arguments": arguments})
        self.record({"kind": "evidence_io_result", "slot": slot,
                     "tool_name": name, "result": result})
        return result

    def budget(self, slot):
        reply = self.io(slot, "get_recovery_budget", {})
        if reply.get("success") is not True:
            return {"tools": 0, "tokens": 0, "replans": 0}
        return reply["remaining_budget"]

    def decide(self, slot, name, observation, budget):
        decision = self.policy.decide(observation, budget)
        self.record({"kind": "evidence_decision", "slot": slot, "tool_name": name,
                     "observation": asdict(observation), "decision": decision})
        return decision["action"]

    def intents(self):
        intents = {}
        for row in self.rows():
            if row["kind"] == "business_dispatch_intent":
                intents[row["intent_id"]] = row
            elif row["kind"] == "effect_resolution" and row["intent_id"] in intents:
                intents[row["intent_id"]] = {**intents[row["intent_id"]], **row}
        return list(intents.values())

    def complete(self, slot, digest, name, result, kind):
        # Persist the terminal control result separately before operation_result,
        # so another crash in that gap cannot turn rejection into dispatch.
        self.record({"kind": "candidate_outcome", "slot": slot, "digest": digest,
                     "name": name, "result": result, "outcome_kind": kind})
        self.end(slot, digest, name, result)
        return result

    def block(self, slot, digest, name, reason, action=Action.STOP, **details):
        result = {"success": False, "status": "NOT_DISPATCHED",
                  "reason_code": reason, "recovery_action": str(action), **details}
        self.record({"kind": "local_block", "slot": slot, "digest": digest, "name": name,
                     "reason_code": reason, "result": result})
        return self.complete(slot, digest, name, result, "local_block")

    def lookup(self, slot, intent, budget):
        attempts = sum(row["kind"] == "receipt_attempt" and row["slot"] == slot
                       for row in self.rows())
        if attempts >= MAX_LOOKUPS_PER_CANDIDATE:
            return {"evidence": "UNKNOWN", "reason": "RECEIPT_ATTEMPT_LIMIT"}
        # Receipt read authority is independent of NEW-write authority.
        action = self.decide(slot, intent["name"],
                             Observation("UNKNOWN", "VALID", "UNKNOWN", True, False), budget)
        if action != Action.QUERY_EFFECT:
            return {"evidence": "UNKNOWN", "reason": "RECEIPT_BUDGET_EXHAUSTED"}
        self.record({"kind": "receipt_attempt", "slot": slot, "intent_id": intent["intent_id"]})
        receipt = self.io(slot, "recovery_lookup", {
            "tool_name": intent["name"], "arguments": intent["arguments"]})
        valid = (
            receipt.get("operation_key") == intent["candidate_key"]
            and receipt.get("tool_name") == intent["name"]
            and receipt.get("arguments") == intent["arguments"]
            and receipt.get("evidence") in {"CONFIRMED", "ABSENT", "UNKNOWN"}
        )
        if receipt.get("evidence") == "CONFIRMED":
            valid = valid and isinstance(receipt.get("result"), dict) and (
                receipt["result"].get("success") is True)
        if receipt.get("evidence") == "ABSENT":
            valid = valid and receipt.get("retry_guaranteed") is True
        if not valid:
            receipt = {"evidence": "CONFLICT", "reason": "RECEIPT_IDENTITY_OR_PROOF_MISMATCH"}
        if receipt["evidence"] in {"CONFIRMED", "ABSENT"}:
            self.record({"kind": "effect_resolution", "intent_id": intent["intent_id"],
                         "evidence": receipt["evidence"], "result": receipt.get("result"),
                         "provenance": receipt})
        return receipt

    def tool(self, function):
        @wraps(function)
        def call(**kwargs):
            name = function.__name__.removeprefix("mcp__business__")
            slot, digest, saved = self.begin(name, {"args": [], "kwargs": kwargs})
            if saved:
                return saved["result"]
            previous = next((r for r in reversed(self.rows())
                             if r["kind"] in {"candidate_outcome", "local_block"}
                             and r["slot"] == slot), None)
            if previous:
                if previous["digest"] != digest or previous["name"] != name:
                    raise RuntimeError("Candidate outcome replay mismatch")
                self.end(slot, digest, name, previous["result"])
                return previous["result"]
            if operation_kind(self.task_id, name, kwargs) == "READ":
                result = function(**kwargs)
                self.end(slot, digest, name, result)
                return result

            group, key = logical_request(self.task_id, name, kwargs), operation_key(name, kwargs)
            prior = next((r for r in reversed(self.rows())
                          if r["kind"] == "candidate_proposal" and r["logical_request"] == group), None)
            self.record({"kind": "candidate_proposal", "slot": slot, "name": name,
                         "arguments": kwargs, "candidate_key": key, "logical_request": group,
                         "revises_candidate": prior["candidate_key"] if prior and
                         prior["candidate_key"] != key else None})
            evidence = "NEW"
            returned = next((i for i in reversed(self.intents())
                             if i["slot"] == slot and i.get("evidence") in {"CONFIRMED", "RETURNED"}), None)
            if returned:
                return self.complete(slot, digest, name, returned["result"], "saved_target_response")
            # Already-confirmed exact calls preserve target idempotency semantics.
            known = next((i for i in reversed(self.intents())
                          if i["candidate_key"] == key and i.get("evidence") == "CONFIRMED"), None)
            if known:
                return self.complete(slot, digest, name, known["result"], "historical_effect")
            budget = self.budget(slot)
            if budget["tools"] <= 0:
                return self.block(slot, digest, name, "BUDGET_EXHAUSTED")
            for intent in self.intents():
                if intent.get("evidence") in {"CONFIRMED", "ABSENT", "RETURNED"}:
                    continue
                if intent["logical_request"] != group:
                    continue
                receipt = self.lookup(slot, intent, budget)
                if receipt["evidence"] not in {"CONFIRMED", "ABSENT"}:
                    action = Action.ESCALATE if receipt["evidence"] == "CONFLICT" else Action.WAIT
                    return self.block(slot, digest, name, "ORIGINAL_EFFECT_UNRESOLVED", action,
                                      original_operation=intent, receipt=receipt)
                if receipt["evidence"] == "CONFIRMED":
                    if intent["candidate_key"] == key:
                        self.decide(slot, name, Observation("CONFIRMED", "UNKNOWN", "UNKNOWN",
                                                           True, True), budget)
                        return self.complete(slot, digest, name, receipt["result"], "historical_effect")
                    return self.block(slot, digest, name, "ORIGINAL_EFFECT_CONFIRMED",
                                      Action.LOCAL_REPLAN, original_operation=intent,
                                      confirmed_result=receipt["result"])
                if intent["candidate_key"] == key:
                    evidence = "ABSENT"
                budget = self.budget(slot)

            if budget["tools"] <= 0:
                return self.block(slot, digest, name, "BUDGET_EXHAUSTED")
            authority_reply = self.io(slot, "get_write_authority", {})
            authority = authority_reply.get("authority", "UNKNOWN")
            budget = self.budget(slot)
            action = self.decide(slot, name, Observation(evidence, authority, "UNKNOWN",
                                                        True, True), budget)
            if action != Action.REFRESH_STATE:
                return self.block(slot, digest, name,
                                  "AUTHORITY_UNAVAILABLE" if authority != "VALID" else "BUDGET_EXHAUSTED",
                                  action, authority_observation=authority_reply)
            attempts = sum(r["kind"] == "refresh_attempt" and r["slot"] == slot for r in self.rows())
            if attempts >= MAX_REFRESH_ATTEMPTS:
                return self.block(slot, digest, name, "REFRESH_ATTEMPT_LIMIT")
            if budget["tools"] < inspection_cost(self.task_id, name):
                return self.block(slot, digest, name, "REFRESH_BUDGET_EXHAUSTED")
            self.record({"kind": "refresh_attempt", "slot": slot, "attempt": attempts + 1,
                         "candidate_key": key})
            facts = self.io(slot, "inspect_action_contract", {"tool_name": name, "arguments": kwargs})
            semantic = facts.get("semantic", "UNKNOWN")
            coverage = facts.get("coverage", {})
            if facts.get("candidate_key") != key or semantic not in {"VALID", "INVALID", "UNKNOWN"}:
                semantic = "UNKNOWN"
            if semantic == "VALID" and (not coverage.get("declared") or coverage.get("missing")
                                       or set(coverage.get("checked", [])) != set(coverage["declared"])):
                semantic = "UNKNOWN"
            budget = facts.get("remaining_budget", {"tools": 0, "tokens": 0, "replans": 0})
            action = self.decide(slot, name, Observation(evidence, authority, semantic, True, True), budget)
            if semantic != "VALID" or action not in {Action.CONTINUE, Action.RETRY}:
                # One refresh has actually run; an unresolved contract is surfaced,
                # never an unbounded REFRESH_STATE loop or fictitious plan repair.
                reason = ("PREDICATE_INVALID" if semantic == "INVALID" else
                          "PREDICATE_UNKNOWN" if semantic == "UNKNOWN" else "BUDGET_EXHAUSTED")
                handler = Action.ESCALATE if semantic == "UNKNOWN" else action
                return self.block(slot, digest, name, reason, handler, inspection=facts)

            self.check()
            intent_id = f"{slot}:{digest}:{sum(i['slot'] == slot for i in self.intents()) + 1}"
            self.record({"kind": "business_dispatch_intent", "intent_id": intent_id,
                         "slot": slot, "name": name, "arguments": kwargs,
                         "candidate_key": key, "logical_request": group})
            # Native target guards are still authoritative at commit time.
            result = function(**kwargs)
            success = isinstance(result, dict) and result.get("success") is True
            self.record({"kind": "effect_resolution", "intent_id": intent_id,
                         "evidence": "CONFIRMED" if success else "RETURNED", "result": result,
                         "provenance": "Direct target response; failed calls may still change state."})
            return self.complete(slot, digest, name, result, "successful_effect" if success else "target_rejection")
        return call
