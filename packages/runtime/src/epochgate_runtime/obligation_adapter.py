"""Host-owned dispatch/reconciliation integration for occurrence binding.

Callbacks operate on public provider APIs only. Reads, model hints and this
client-side gate do not establish an atomic external commit-time predicate.
"""

from dataclasses import dataclass
import json

from epochgate_runtime.obligations import digest


@dataclass(frozen=True)
class Receipt:
    operation_id: str
    payload_digest: str
    status: str
    evidence_id: str
    attempt: int
    result: object = None
    delivery_fenced: bool = False


@dataclass(frozen=True)
class StateObservation:
    quantity: int
    provider_version: str
    evidence_id: str
    source: str


@dataclass(frozen=True)
class PhaseObservation:
    expected_phase: str | None
    next_phase: str | None
    evidence_id: str
    source: str


class ObligationAdapter:
    def __init__(self, ledger, *, dispatch, lookup=None, observe=None, propose_binding=None,
                 observe_phase=None):
        self.ledger, self.dispatch = ledger, dispatch
        self.lookup, self.observe, self.propose_binding = lookup, observe, propose_binding
        self.observe_phase = observe_phase

    def _settle(self, intent, receipt):
        if not isinstance(receipt, Receipt) or receipt.operation_id != intent["operation"]:
            raise ValueError("Provider receipt identity mismatch")
        self.ledger.resolve(
            receipt.operation_id, status=receipt.status,
            payload_digest=receipt.payload_digest, evidence_id=receipt.evidence_id,
            attempt=receipt.attempt,
            result=receipt.result, delivery_fenced=receipt.delivery_fenced)

    def _refresh(self):
        if self.observe_phase:
            revision = self.ledger.observation_revision()
            transition = self.observe_phase(self.ledger.view())
            if transition is not None:
                if not isinstance(transition, PhaseObservation):
                    raise ValueError("Phase collector must return a public PhaseObservation")
                self.ledger.transition_phase(transition.expected_phase, transition.next_phase,
                    evidence_id=transition.evidence_id, source=transition.source,
                    expected_revision=revision)
        if self.observe:
            for obligation in self.ledger.obligations.values():
                if (obligation.mode != "state_target" or
                        not self.ledger.view()["remaining"][obligation.obligation_id]["phase_active"]):
                    continue
                revision = self.ledger.observation_revision()
                fact = self.observe(obligation)
                if fact is not None:
                    if not isinstance(fact, StateObservation):
                        raise ValueError("State collector must return a public StateObservation")
                    self.ledger.observe(obligation.obligation_id, quantity=fact.quantity,
                        provider_version=fact.provider_version, evidence_id=fact.evidence_id,
                        source=fact.source, expected_revision=revision)

    def call(self, candidate_id, name, arguments):
        """Use candidate_id for exact replay, runtime operation_id for provider I/O.

        UNKNOWN never permits resend; fenced, certified absence can permit retry.
        Only a predecessor identified by the gate is queried, at most once here.
        """
        arguments = json.loads(json.dumps(arguments, allow_nan=False))
        self._refresh()
        hint = None
        if self.propose_binding:
            # Only public contracts, provider evidence and recorded progress are supplied.
            # A hint cannot create an obligation or change its approved quantity.
            hint = self.propose_binding({
                "manifest": self.ledger.manifest, "progress": self.ledger.view(),
                "candidate": {"tool": name, "arguments": arguments}})
            if not isinstance(hint, str) or not hint:
                return {"status": "NOT_DISPATCHED", "action": "BLOCK",
                        "relation": "UNRESOLVED", "reason": "MODEL_BINDING_UNRESOLVED"}
        decision = self.ledger.reserve(candidate_id, name, arguments, proposed_obligation=hint)
        queried = set()
        while decision.action == "RECONCILE" and self.lookup and decision.operation_id not in queried:
            queried.add(decision.operation_id)
            intent = self.ledger.intent(decision.operation_id)
            self._settle(intent, self.lookup(intent))
            self._refresh()
            decision = self.ledger.reserve(candidate_id, name, arguments, proposed_obligation=hint)
        if decision.action == "REPLAY":
            return {"status": "REPLAYED", "operation_id": decision.operation_id,
                    "relation": decision.relation, "result": decision.result}
        if decision.action != "DISPATCH":
            return decision.feedback()
        intent = self.ledger.intent(decision.operation_id)
        # Recheck lease immediately before I/O. It cannot fence an uncooperative
        # remote provider after this check; provider-side support is still needed.
        self.ledger.check_dispatch(decision.operation_id, intent["attempt"])
        try:
            receipt = self.dispatch(name, arguments, {
                "operation_id": decision.operation_id, "payload_digest": digest([name, arguments]),
                "quantity": decision.quantity, "obligation_id": decision.obligation_id,
                "attempt": intent["attempt"], "expected_provider_version": intent["state_version"]})
            self._settle(intent, receipt)
        except Exception:
            # The already durable intent remains UNKNOWN, including partial errors
            # and errors after external commit but before local result persistence.
            raise
        return {"status": receipt.status, "relation": decision.relation,
                "operation_id": decision.operation_id, "result": receipt.result}
