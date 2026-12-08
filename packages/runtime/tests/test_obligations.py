"""Mechanism qualification only: no model inference or benchmark scoring."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import uuid

import pytest

from epochgate_runtime.durable import Queue
from epochgate_runtime.obligations import Obligation, ObligationLedger, ToolContract
from epochgate_runtime.obligation_adapter import ObligationAdapter, Receipt, StateObservation
from epochgate_runtime.obligation_proposals import PublicProposalClient


def setup(tmp_path, mode="cumulative", target=2, goals=None, tools=None):
    queue = Queue(tmp_path / "queue.sqlite")
    job = queue.submit({"task": "public-unit-task"}, "test-job")
    lease = queue.claim("worker", 120)
    goal = Obligation("cart", "cart.add", {"cart": "c1", "product": "p1"},
                      mode, target, "public-task:/goal")
    tool = ToolContract("add", "cart.add", {"cart": "cart", "product": "product"},
                        "quantity", metadata_arguments=("label",), footprint_complete=True,
                        source_ref="reviewed-tool:/add")
    goals, tools = goals or [goal], tools or [tool]
    ledger = ObligationLedger(queue, job, lease["epoch"], "worker", goals, tools)
    return queue, lease, ledger, goals, tools


ARGS = {"cart": "c1", "product": "p1", "quantity": 1}


class Provider:
    def __init__(self):
        self.quantity = 0
        self.version = 0
        self.calls = []
        self.receipts = {}
        self.lookups = []
        self.lose_ack = False

    def dispatch(self, name, arguments, context):
        self.calls.append(context["operation_id"])
        self.quantity += arguments["quantity"]
        self.version += 1
        receipt = Receipt(context["operation_id"], context["payload_digest"], "CONFIRMED",
                          "receipt-" + uuid.uuid4().hex, context["attempt"],
                          {"quantity": self.quantity})
        self.receipts[context["operation_id"]] = receipt
        if self.lose_ack:
            raise TimeoutError("Acknowledgement lost after external effect")
        return receipt

    def lookup(self, intent):
        self.lookups.append(intent["operation"])
        return self.receipts.get(intent["operation"], Receipt(
            intent["operation"], intent["payload_digest"], "UNKNOWN", "query-" + uuid.uuid4().hex,
            intent["attempt"]))

    def observe(self, goal):
        return StateObservation(self.quantity, str(self.version), "read-" + uuid.uuid4().hex,
                                "public-provider:/cart")


def test_same_arguments_can_fulfill_two_required_occurrences(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    provider = Provider()
    adapter = ObligationAdapter(ledger, dispatch=provider.dispatch)
    a = adapter.call("candidate-a", "add", ARGS)
    b = adapter.call("candidate-b", "add", ARGS)
    assert a["status"] == b["status"] == "CONFIRMED"
    assert a["operation_id"] != b["operation_id"]
    assert provider.quantity == 2
    assert adapter.call("candidate-c", "add", ARGS)["relation"] == "ALREADY_SATISFIED"
    assert len(provider.calls) == 2


def test_exact_candidate_replay_returns_original_result(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    provider = Provider()
    adapter = ObligationAdapter(ledger, dispatch=provider.dispatch)
    first = adapter.call("a", "add", ARGS)
    assert adapter.call("a", "add", ARGS)["result"] == first["result"]
    assert len(provider.calls) == 1
    assert adapter.call("a", "add", {**ARGS, "quantity": 2})["reason"] == "CANDIDATE_REPLAY_MISMATCH"


def test_changed_reviewed_metadata_cannot_duplicate_satisfied_work(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path, target=1)
    provider = Provider()
    adapter = ObligationAdapter(ledger, dispatch=provider.dispatch)
    adapter.call("a", "add", {**ARGS, "label": "old"})
    blocked = adapter.call("new-random-model-id", "add", {**ARGS, "label": "new"})
    assert blocked["relation"] == "ALREADY_SATISFIED"
    assert provider.quantity == 1


def test_target_state_refills_after_publicly_observed_clear(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path, mode="state_target", target=1)
    provider = Provider()
    adapter = ObligationAdapter(ledger, dispatch=provider.dispatch, observe=provider.observe)
    adapter.call("a", "add", ARGS)
    provider.quantity, provider.version = 0, 2
    refill = adapter.call("after-clear", "add", ARGS)
    assert refill["status"] == "CONFIRMED"
    assert len(provider.calls) == 2 and provider.quantity == 1
    assert adapter.call("third", "add", ARGS)["relation"] == "ALREADY_SATISFIED"


def test_cumulative_task_does_not_reopen_after_external_clear(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path, target=1)
    provider = Provider()
    adapter = ObligationAdapter(ledger, dispatch=provider.dispatch, observe=provider.observe)
    adapter.call("a", "add", ARGS)
    provider.quantity = 0
    assert adapter.call("b", "add", ARGS)["relation"] == "ALREADY_SATISFIED"


def test_unsupported_or_stale_state_cannot_authorize_dispatch(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path, mode="state_target")
    assert ledger.reserve("a", "add", ARGS).reason == "FRESH_PUBLIC_STATE_REQUIRED"
    ledger.observe("cart", quantity=0, provider_version="v1", evidence_id="read-1", source="public",
                   expected_revision=ledger.observation_revision())
    reserved = ledger.reserve("a", "add", ARGS)
    ledger.resolve(reserved.operation_id, status="CONFIRMED",
                   payload_digest=ledger.intent(reserved.operation_id)["payload_digest"],
                   evidence_id="receipt", result={"ok": True}, attempt=1)
    ledger.observe("cart", quantity=0, provider_version="v1", evidence_id="read-1", source="public",
                   expected_revision=ledger.observation_revision())
    assert ledger.reserve("b", "add", ARGS).reason == "FRESH_PUBLIC_STATE_REQUIRED"


def test_unknown_changed_candidate_remains_blocked(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    a = ledger.reserve("a", "add", ARGS)
    b = ledger.reserve("b", "add", {**ARGS, "label": "regenerated"})
    assert b.action == "RECONCILE" and b.operation_id == a.operation_id
    assert len(ledger.view()["intents"]) == 1


def test_ack_loss_recovers_provider_receipt_without_redispatch(tmp_path):
    queue, lease, ledger, goals, tools = setup(tmp_path, target=1)
    provider = Provider()
    provider.lose_ack = True
    adapter = ObligationAdapter(ledger, dispatch=provider.dispatch, lookup=provider.lookup)
    with pytest.raises(TimeoutError):
        adapter.call("a", "add", ARGS)
    reopened = ObligationLedger(queue, "test-job", lease["epoch"], "worker", goals, tools)
    resumed = ObligationAdapter(reopened, dispatch=provider.dispatch, lookup=provider.lookup)
    assert resumed.call("a", "add", ARGS)["status"] == "REPLAYED"
    assert len(provider.calls) == 1 and not reopened.pending()


def test_partial_failure_does_not_release_reservation(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    def fails(*args):
        raise RuntimeError("Some writes completed before this error")
    adapter = ObligationAdapter(ledger, dispatch=fails)
    with pytest.raises(RuntimeError):
        adapter.call("a", "add", ARGS)
    assert ledger.pending()[0]["status"] == "UNKNOWN"
    assert adapter.call("b", "add", ARGS)["reason"] == "CONFLICTING_PENDING_EFFECT"


def test_independent_known_footprints_make_progress_without_querying_other_pending(tmp_path):
    goals = [
        Obligation("a", "add", {"object": "a"}, "cumulative", 1, "task:/a"),
        Obligation("b", "add", {"object": "b"}, "cumulative", 1, "task:/b"),
    ]
    tool = ToolContract("add", "add", {"object": "object"}, footprint_complete=True,
                        source_ref="reviewed")
    _, _, ledger, _, _ = setup(tmp_path, goals=goals, tools=[tool])
    ledger.reserve("a", "add", {"object": "a"})
    queries = []
    def dispatch(name, args, context):
        return Receipt(context["operation_id"], context["payload_digest"], "CONFIRMED",
                       "provider:/b", context["attempt"], {"ok": True})
    adapter = ObligationAdapter(ledger, dispatch=dispatch, lookup=lambda i: queries.append(i))
    assert adapter.call("b", "add", {"object": "b"})["status"] == "CONFIRMED"
    assert queries == []


@pytest.mark.parametrize("complete,shared", [(False, ()), (True, ("tenant-budget",))])
def test_unqualified_footprint_or_shared_budget_blocks_independent_request(tmp_path, complete, shared):
    goals = [
        Obligation("a", "add", {"object": "a"}, "cumulative", 1, "task:/a", shared_scopes=shared),
        Obligation("b", "add", {"object": "b"}, "cumulative", 1, "task:/b", shared_scopes=shared),
    ]
    tool = ToolContract("add", "add", {"object": "object"}, footprint_complete=complete, source_ref="reviewed")
    _, _, ledger, _, _ = setup(tmp_path, goals=goals, tools=[tool])
    ledger.reserve("a", "add", {"object": "a"})
    assert ledger.reserve("b", "add", {"object": "b"}).action == "RECONCILE"


def test_model_hint_cannot_create_or_substitute_obligation(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    assert ledger.reserve("a", "add", ARGS, proposed_obligation="hallucinated").reason == "MODEL_BINDING_NOT_SUPPORTED"
    assert not ledger.view()["intents"]


@pytest.mark.parametrize("quantity", [0, -1, True, 1.0, "1", None])
def test_invalid_quantities_are_rejected(tmp_path, quantity):
    _, _, ledger, _, _ = setup(tmp_path)
    assert ledger.reserve("a", "add", {**ARGS, "quantity": quantity}).action == "BLOCK"
    assert not ledger.view()["intents"]


def test_unmodeled_effect_field_is_not_silently_ignored(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    assert ledger.reserve("a", "add", {**ARGS, "clear_cart_first": True}).reason == "UNMODELED_EFFECT_FIELD"


def test_conflicting_or_unfenced_receipts_cannot_release_pending(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    first = ledger.reserve("a", "add", ARGS)
    intent = ledger.intent(first.operation_id)
    with pytest.raises(ValueError, match="recorded request"):
        ledger.resolve(first.operation_id, status="CONFIRMED", payload_digest="other",
                       evidence_id="forged", result={}, attempt=1)
    with pytest.raises(ValueError, match="fencing"):
        ledger.resolve(first.operation_id, status="ABSENT", payload_digest=intent["payload_digest"],
                       evidence_id="empty-read", attempt=1)
    assert ledger.pending()


def test_certified_absence_allows_same_operation_retry_and_fences_old_attempt_receipts(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    first = ledger.reserve("a", "add", ARGS)
    intent = ledger.intent(first.operation_id)
    ledger.resolve(first.operation_id, status="ABSENT", payload_digest=intent["payload_digest"],
                   evidence_id="terminal-no-effect", delivery_fenced=True, attempt=1)
    second = ledger.reserve("a", "add", ARGS)
    assert second.operation_id == first.operation_id
    assert ledger.intent(first.operation_id)["attempt"] == 2
    with pytest.raises(ValueError, match="current attempt"):
        ledger.resolve(first.operation_id, status="ABSENT", payload_digest=intent["payload_digest"],
                       evidence_id="old-absence", delivery_fenced=True, attempt=1)
    assert ledger.pending()


def test_receipt_identity_checked_by_adapter(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    def dispatch(name, args, ctx):
        return Receipt("wrong", ctx["payload_digest"], "CONFIRMED", "read", ctx["attempt"], {})
    adapter = ObligationAdapter(ledger, dispatch=dispatch)
    with pytest.raises(ValueError, match="identity"):
        adapter.call("a", "add", ARGS)
    assert ledger.pending()


def test_no_effect_replacement_is_recorded_in_lineage(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    first = ledger.reserve("a", "add", ARGS)
    intent = ledger.intent(first.operation_id)
    ledger.resolve(first.operation_id, status="ABSENT", payload_digest=intent["payload_digest"],
                   evidence_id="terminal", delivery_fenced=True, attempt=1)
    replacement = ledger.reserve("b", "add", {**ARGS, "quantity": 2})
    assert replacement.relation == "REPLACEMENT_OF"
    events = [json.loads(e["data"]) for e in ledger.view()["events"] if e["kind"] == "durable_intent"]
    assert events[-1]["predecessor"] == first.operation_id


def test_replaced_predecessor_cannot_acquire_a_second_successor(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path, target=3)
    first = ledger.reserve("a", "add", ARGS)
    intent = ledger.intent(first.operation_id)
    ledger.resolve(first.operation_id, status="ABSENT", payload_digest=intent["payload_digest"],
                   evidence_id="terminal", delivery_fenced=True, attempt=1)
    replacement = ledger.reserve("b", "add", ARGS)
    successor = ledger.intent(replacement.operation_id)
    ledger.resolve(replacement.operation_id, status="CONFIRMED", payload_digest=successor["payload_digest"],
                   evidence_id="receipt", result={"ok": True}, attempt=1)
    assert ledger.reserve("a", "add", ARGS).reason == "ORIGINAL_OCCURRENCE_REPLACED"
    assert ledger.reserve("c", "add", ARGS).relation == "NEW_REQUIRED_OCCURRENCE"


def test_dependency_requires_actual_confirmed_progress(tmp_path):
    goals = [
        Obligation("a", "add", {"object": "a"}, "cumulative", 1, "task:/a"),
        Obligation("b", "add", {"object": "b"}, "cumulative", 1, "task:/b", dependencies=("a",)),
    ]
    tool = ToolContract("add", "add", {"object": "object"}, footprint_complete=True, source_ref="reviewed")
    _, _, ledger, _, _ = setup(tmp_path, goals=goals, tools=[tool])
    assert ledger.reserve("b", "add", {"object": "b"}).reason == "DEPENDENCY_NOT_CONFIRMED"


def test_concurrent_reservations_cannot_oversubscribe_one_remaining_unit(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path, target=1)
    with ThreadPoolExecutor(2) as executor:
        results = list(executor.map(lambda candidate: ledger.reserve(candidate, "add", ARGS), ("a", "b")))
    assert sorted(r.action for r in results) == ["DISPATCH", "RECONCILE"]
    assert len(ledger.pending()) == 1


def test_task_rebinding_and_expired_lease_fail(tmp_path):
    queue, lease, ledger, goals, tools = setup(tmp_path)
    with pytest.raises(ValueError, match="changed"):
        ObligationLedger(queue, "test-job", lease["epoch"], "worker",
                         [replace(goals[0], target=3)], tools)
    with queue.transaction() as db:
        db.execute("UPDATE jobs SET deadline=0 WHERE id='test-job'")
    with pytest.raises(RuntimeError, match="lease"):
        ledger.reserve("a", "add", ARGS)


def test_deactivation_blocks_dispatch_and_preserves_unknown(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path)
    first = ledger.reserve("a", "add", ARGS)
    ledger.deactivate()
    with pytest.raises(RuntimeError, match="eligible"):
        ledger.check_dispatch(first.operation_id, 1)
    assert ledger.reserve("b", "add", ARGS).reason == "TASK_INACTIVE"
    assert ledger.pending()


def test_ambiguous_matching_obligations_cannot_be_chosen_by_model(tmp_path):
    goals = [Obligation("a", "add", {"object": "x"}, "cumulative", 1, "task:/a"),
             Obligation("b", "add", {"object": "x"}, "cumulative", 1, "task:/b")]
    tool = ToolContract("add", "add", {"object": "object"}, source_ref="reviewed")
    _, _, ledger, _, _ = setup(tmp_path, goals=goals, tools=[tool])
    assert ledger.reserve("a", "add", {"object": "x"}, proposed_obligation="a").reason == "AMBIGUOUS_OBLIGATION"


def test_public_draft_citations_cannot_create_execution_authority():
    responses = iter([
        {"obligations": [{"effect": "add", "resource": {"object": "x"}, "mode": "state_target",
                         "target": 2, "citations": [{"source_id": "task", "quote": "Add two items"}]}]},
        {"obligations": [{"effect": "add", "resource": {"object": "x"}, "mode": "state_target",
                         "target": 2, "citations": [{"source_id": "task", "quote": "Invented permission"}]}]},
    ])
    client = PublicProposalClient(lambda *_: next(responses))
    draft = client.draft({"task": "Add two items to the cart."}, [])
    assert draft.status == "UNREVIEWED" and len(draft.proposed) == 1
    assert not client.draft({"task": "Add two items to the cart."}, []).proposed


def test_late_public_read_does_not_revive_a_pre_dispatch_snapshot(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path, mode="state_target")
    old_revision = ledger.observation_revision()
    ledger.observe("cart", quantity=0, provider_version="1", evidence_id="first",
                   source="public", expected_revision=old_revision)
    ledger.reserve("a", "add", ARGS)
    with pytest.raises(ValueError, match="overlapped"):
        ledger.observe("cart", quantity=0, provider_version="1", evidence_id="late",
                       source="public", expected_revision=old_revision)


def test_observed_excess_is_not_reported_as_exact_target_satisfaction(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path, mode="state_target", target=1)
    ledger.observe("cart", quantity=2, provider_version="1", evidence_id="read",
                   source="public", expected_revision=ledger.observation_revision())
    decision = ledger.reserve("a", "add", ARGS)
    assert decision.reason == "STATE_EXCEEDS_TARGET"
    assert decision.relation == "UNRESOLVED" and not ledger.pending()


def test_shared_scope_write_invalidates_other_effect_state_observation(tmp_path):
    goals = [
        Obligation("a", "add-a", {"object": "a"}, "cumulative", 1, "task:/a",
                   shared_scopes=("shared-state",)),
        Obligation("b", "add-b", {"object": "b"}, "state_target", 1, "task:/b",
                   shared_scopes=("shared-state",)),
    ]
    tools = [ToolContract(name, effect, {"object": "object"}, footprint_complete=True, source_ref="reviewed")
             for name, effect in [("a", "add-a"), ("b", "add-b")]]
    _, _, ledger, _, _ = setup(tmp_path, goals=goals, tools=tools)
    ledger.observe("b", quantity=0, provider_version="1", evidence_id="read-b",
                   source="public", expected_revision=ledger.observation_revision())
    a = ledger.reserve("a", "a", {"object": "a"})
    ledger.resolve(a.operation_id, status="CONFIRMED",
                   payload_digest=ledger.intent(a.operation_id)["payload_digest"],
                   evidence_id="receipt-a", attempt=1, result={})
    assert ledger.reserve("b", "b", {"object": "b"}).reason == "FRESH_PUBLIC_STATE_REQUIRED"


def test_state_precondition_is_bound_to_the_dispatch_context(tmp_path):
    _, _, ledger, _, _ = setup(tmp_path, mode="state_target")
    contexts = []
    def observe(goal):
        return StateObservation(0, "provider-version-7", "read", "public")
    def dispatch(name, args, ctx):
        contexts.append(ctx)
        return Receipt(ctx["operation_id"], ctx["payload_digest"], "CONFIRMED",
                       "receipt", ctx["attempt"], {"ok": True})
    assert ObligationAdapter(ledger, dispatch=dispatch, observe=observe).call("a", "add", ARGS)["status"] == "CONFIRMED"
    assert contexts[0]["expected_provider_version"] == "provider-version-7"


def test_real_process_death_after_independent_provider_commit(tmp_path):
    queue, _, ledger, goals, tools = setup(tmp_path, target=1)
    with queue.transaction() as db:
        db.execute("UPDATE jobs SET deadline=0 WHERE id='test-job'")
    code = r'''
import json, os, sqlite3, sys
from epochgate_runtime.durable import Queue
from epochgate_runtime.obligations import Obligation, ObligationLedger, ToolContract
root = sys.argv[1]
queue = Queue(root + "/queue.sqlite")
lease = queue.claim("crashing-worker", 120)
goal = Obligation("cart", "cart.add", {"cart":"c1","product":"p1"},
                  "cumulative", 1, "public-task:/goal")
tool = ToolContract("add", "cart.add", {"cart":"cart","product":"product"},
                    "quantity", metadata_arguments=("label",), footprint_complete=True,
                    source_ref="reviewed-tool:/add")
ledger = ObligationLedger(queue, "test-job", lease["epoch"], "crashing-worker", [goal], [tool])
decision = ledger.reserve("a", "add", {"cart":"c1","product":"p1","quantity":1})
intent = ledger.intent(decision.operation_id)
with sqlite3.connect(root + "/provider.sqlite") as db:
    db.execute("CREATE TABLE effects(operation TEXT PRIMARY KEY, payload TEXT, amount INTEGER)")
    db.execute("INSERT INTO effects VALUES(?,?,1)", (intent["operation"], intent["payload_digest"]))
os._exit(86)
'''
    killed = subprocess.run([sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, timeout=20)
    assert killed.returncode == 86, killed.stderr
    with queue.transaction() as db:
        db.execute("UPDATE jobs SET deadline=0 WHERE id='test-job'")
    lease = queue.claim("recovery-worker", 120)
    resumed = ObligationLedger(queue, "test-job", lease["epoch"], "recovery-worker", goals, tools)
    def lookup(intent):
        with sqlite3.connect(tmp_path / "provider.sqlite") as db:
            row = db.execute("SELECT payload,amount FROM effects WHERE operation=?", (intent["operation"],)).fetchone()
        return Receipt(intent["operation"], row[0], "CONFIRMED", "provider:/durable-row",
                       intent["attempt"], {"amount": row[1]})
    def forbidden_dispatch(*args):
        pytest.fail("Recovery must not redispatch a confirmed provider effect")
    adapter = ObligationAdapter(resumed, dispatch=forbidden_dispatch, lookup=lookup)
    assert adapter.call("a", "add", ARGS)["status"] == "REPLAYED"
    with sqlite3.connect(tmp_path / "provider.sqlite") as db:
        assert db.execute("SELECT COUNT(*),SUM(amount) FROM effects").fetchone() == (1, 1)
