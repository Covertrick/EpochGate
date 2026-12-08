"""Mechanism tests with synthetic public fixtures, not model-effect results."""
from dataclasses import asdict
import pytest

from epochgate_runtime.durable import Queue
from epochgate_runtime.obligations import ObligationLedger, ToolContract
from epochgate_runtime.obligation_proposals import GoalDraft, PublicProposalClient
from epochgate_runtime.goal_bindings import bind_goals, compile_cart_phase, matching_products
from epochgate_runtime.obligation_adapter import ObligationAdapter, Receipt, StateObservation


def goal(fields=None):
    return {"id":"buy", "kind":"purchase", "description":"Buy two earbuds.",
            "citations":[{"source_id":"task", "quote":"Buy two earbuds"}],
            "fields":fields or {"items":[{"name":"wireless earbuds", "quantity":2,
                                         "min_rating":3.9, "min_reviews":6}]}}


def test_goal_survives_missing_all_invocation_parameters():
    client = PublicProposalClient(lambda *_: {"goals":[goal()], "unresolved":["Address unknown"]})
    draft = client.goals({"task":"Buy two earbuds."})
    assert len(draft.goals) == 1 and draft.status == "UNREVIEWED"
    bindings = bind_goals(draft, {})
    assert bindings[0]["items"][0]["requirement"]["quantity"] == 2
    assert bindings[0]["missing"] and bindings[0]["status"] == "UNREVIEWED"


def test_citations_cannot_rescue_an_invented_goal():
    bad = goal()
    bad["citations"][0]["quote"] = "Buy ten earbuds"
    draft = PublicProposalClient(lambda *_: {"goals":[bad]}).goals({"task":"Buy two earbuds."})
    assert not draft.goals and draft.unresolved


def test_visible_qualifying_product_prevents_false_absence():
    item = goal()["fields"]["items"][0]
    products = [{"product_id":734, "product_type":"wireless earbuds",
                 "inventory_quantity":2, "rating":3.9, "num_product_reviews":8}]
    assert [p["product_id"] for p in matching_products(item, products)] == [734]
    products[0]["num_product_reviews"] = 5
    assert not matching_products(item, products)


def test_named_card_presence_resolves_conditional_branch():
    draft = GoalDraft((goal({"items":[{"name":"earbuds","quantity":1}],
                             "payment_preference":"HSBC", "payment_fallback":"available"}),), ())
    evidence = {"payment_cards":[{"payment_card_id":411,"card_name":"HSBC"},
                                  {"payment_card_id":900,"card_name":"Visa"}],
                "cards_complete":True}
    binding = bind_goals(draft, evidence)[0]
    assert binding["payment_card_id"] == 411 and binding["payment_branch"] == "NAMED_CARD_PRESENT"


def test_fallback_requires_complete_card_list_and_preserves_ambiguity():
    draft = GoalDraft((goal({"items":[{"name":"earbuds","quantity":1}],
                             "payment_preference":"HSBC", "payment_fallback":"available"}),), ())
    facts = {"payment_cards":[{"payment_card_id":900,"card_name":"Visa"}]}
    assert bind_goals(draft, facts)[0]["payment_card_id"] is None
    facts["cards_complete"] = True
    assert bind_goals(draft, facts)[0]["payment_card_id"] == 900


def test_color_preference_requires_coverage_not_just_a_visible_fallback():
    item = {"name":"sweater","quantity":2,"color_preference":["yellow","orange"]}
    draft = GoalDraft((goal({"items":[item]}),), ())
    facts = {"products":[{"product_id":1,"name":"sweater","color":"orange","inventory_quantity":2}]}
    assert bind_goals(draft, facts)[0]["items"][0]["product_id"] is None
    facts["product_coverage"] = {"sweater":{"complete":True}}
    assert bind_goals(draft, facts)[0]["items"][0]["product_id"] == 1


def ledger(tmp_path, restoration=False):
    q = Queue(tmp_path/"queue.sqlite")
    job = q.submit({"task":"phase test"}, "phase-job")
    lease = q.claim("worker", 120)
    goals = compile_cart_phase(phase="purchase", targets=[{"product_id":1,"quantity":1}],
                               source_ref="reviewed:user", host_reviewed=True)
    if restoration:
        goals += compile_cart_phase(phase="restore", targets=[{"product_id":1,"quantity":2}],
                                    source_ref="reviewed:initial-cart", host_reviewed=True)
    tool = ToolContract("add","cart.add",{"product":"product"},quantity_argument="quantity",
                        footprint_complete=True,source_ref="reviewed:cart-add")
    return ObligationLedger(q,job,lease["epoch"],"worker",goals,[tool])


def activate(l, old=None, new="purchase"):
    l.transition_phase(old,new,evidence_id=f"public:{old}:{new}",source="public:order-and-cart",
                       expected_revision=l.observation_revision())


def test_compilation_requires_host_review():
    with pytest.raises(ValueError, match="host review"):
        compile_cart_phase(phase="purchase",targets=[{"product_id":1,"quantity":1}],source_ref="task")


def test_phase_is_inactive_until_reviewed_public_activation(tmp_path):
    l = ledger(tmp_path)
    assert l.reserve("a","add",{"product":"1","quantity":1}).reason == "PHASE_INACTIVE"
    activate(l)
    assert l.reserve("a","add",{"product":"1","quantity":1}).reason == "FRESH_PUBLIC_STATE_REQUIRED"


def test_cart_clear_after_purchase_does_not_reopen_retired_stage(tmp_path):
    l = ledger(tmp_path)
    activate(l)
    state = {"quantity":0, "version":0}
    def read(o):
        state["version"] += 1
        return StateObservation(state["quantity"],str(state["version"]),
                                f"read-{state['version']}","public:cart")
    def dispatch(name,args,ctx):
        state["quantity"] += args["quantity"]
        return Receipt(ctx["operation_id"],ctx["payload_digest"],"CONFIRMED",
                       "public:receipt",ctx["attempt"],{"ok":True})
    adapter = ObligationAdapter(l,dispatch=dispatch,observe=read)
    assert adapter.call("a","add",{"product":"1","quantity":1})["status"] == "CONFIRMED"
    activate(l, "purchase", None)
    state["quantity"] = 0
    assert adapter.call("b","add",{"product":"1","quantity":1})["reason"] == "PHASE_INACTIVE"
    with pytest.raises(ValueError,match="retired"):
        l.transition_phase(None,"purchase",evidence_id="fresh-after-completion",source="public",
                           expected_revision=l.observation_revision())


def test_restoration_uses_its_own_target_and_persists(tmp_path):
    l = ledger(tmp_path,restoration=True)
    activate(l)
    activate(l,"purchase","restore")
    l.observe("restore:cart:0",quantity=0,provider_version="v2",evidence_id="restore-read",
              source="public:cart",expected_revision=l.observation_revision())
    restored = ObligationLedger(l.queue,l.job,l.epoch,l.worker,list(l.obligations.values()),list(l.tools.values()))
    decision = restored.reserve("restore-add","add",{"product":"1","quantity":2})
    assert decision.action == "DISPATCH" and decision.obligation_id == "restore:cart:0"


def test_unknown_effect_and_stale_read_cannot_move_phase(tmp_path):
    l = ledger(tmp_path,restoration=True)
    activate(l)
    version = l.observation_revision()
    l.observe("purchase:cart:0",quantity=0,provider_version="v1",evidence_id="read",
              source="public:cart",expected_revision=version)
    decision = l.reserve("a","add",{"product":"1","quantity":1})
    with pytest.raises(ValueError,match="overlapped"):
        l.transition_phase("purchase","restore",evidence_id="late-read",source="public",
                           expected_revision=version)
    with pytest.raises(ValueError,match="Pending"):
        activate(l,"purchase","restore")
    assert l.pending()[0]["operation"] == decision.operation_id


def test_phase_change_invalidates_observations_in_next_stage(tmp_path):
    l = ledger(tmp_path,restoration=True)
    l.observe("restore:cart:0",quantity=0,provider_version="old",evidence_id="old",
              source="public:cart",expected_revision=l.observation_revision())
    activate(l)
    activate(l,"purchase","restore")
    assert l.reserve("a","add",{"product":"1","quantity":1}).reason == "FRESH_PUBLIC_STATE_REQUIRED"


def test_old_candidate_cannot_transfer_its_occurrence_to_restoration(tmp_path):
    l = ledger(tmp_path,restoration=True)
    activate(l)
    l.observe("purchase:cart:0",quantity=0,provider_version="1",evidence_id="read",
              source="public:cart",expected_revision=l.observation_revision())
    first = l.reserve("a","add",{"product":"1","quantity":1})
    l.resolve(first.operation_id,status="ABSENT",payload_digest=l.intent(first.operation_id)["payload_digest"],
              evidence_id="no-effect",attempt=1,delivery_fenced=True)
    activate(l,"purchase","restore")
    assert l.reserve("a","add",{"product":"1","quantity":1}).reason == "CANDIDATE_OBLIGATION_MISMATCH"


def test_one_progress_evidence_id_cannot_activate_two_stages(tmp_path):
    l = ledger(tmp_path,restoration=True)
    l.transition_phase(None,"purchase",evidence_id="single-read",source="public",
                       expected_revision=l.observation_revision())
    with pytest.raises(ValueError,match="reused"):
        l.transition_phase("purchase","restore",evidence_id="single-read",source="public",
                           expected_revision=l.observation_revision())


def test_home_destination_binding_does_not_select_home_for_parents():
    item = {"name":"earbuds","quantity":2,"destinations":[
        {"name":"home","quantity":1,"gift_wrap":False},
        {"name":"parents' home","quantity":1,"gift_wrap":True}]}
    draft = GoalDraft((goal({"items":[item]}),), ())
    b = bind_goals(draft,{"addresses":[{"address_id":161,"name":"Home"}]})[0]
    assert [d["address_id"] for d in b["items"][0]["destinations"]] == [161,None]


def test_native_integer_product_ids_use_reviewed_encoding(tmp_path):
    q = Queue(tmp_path/"native.sqlite")
    job = q.submit({"task":"native integer"}, "native-job")
    lease = q.claim("worker",120)
    goals = compile_cart_phase(phase="purchase",targets=[{"product_id":734,"quantity":2}],
                               source_ref="reviewed:task",host_reviewed=True)
    tool = ToolContract("amazon.add_product_to_cart","cart.add",{"product":"product_id"},
                        quantity_argument="quantity",fixed_effect_arguments={"clear_cart_first":False},
                        footprint_complete=True,source_ref="reviewed:native-api",
                        resource_encodings={"product":"integer"})
    l = ObligationLedger(q,job,lease["epoch"],"worker",goals,[tool])
    activate(l)
    l.observe("purchase:cart:0",quantity=0,provider_version="1",evidence_id="read",
              source="public:cart",expected_revision=l.observation_revision())
    assert l.reserve("bad","amazon.add_product_to_cart",
                     {"product_id":True,"quantity":1,"clear_cart_first":False}).action == "BLOCK"
    assert l.reserve("clear","amazon.add_product_to_cart",
                     {"product_id":734,"quantity":1,"clear_cart_first":True}).reason == "EFFECT_CONSTRAINT_MISMATCH"
    assert l.reserve("a","amazon.add_product_to_cart",
                     {"product_id":734,"quantity":1,"clear_cart_first":False}).action == "DISPATCH"


def test_product_binding_does_not_approve_checkout_with_unrelated_cart_items():
    draft = GoalDraft((goal({"items":[{"name":"earbuds","quantity":1}]}),), ())
    facts = {"products":[{"product_id":1,"name":"earbuds","inventory_quantity":2}],
             "current_cart":{"cart_items":[{"product_id":1,"quantity":1},{"product_id":99,"quantity":3}]}}
    b = bind_goals(draft,facts)[0]
    assert b["items"][0]["product_id"] == 1
    assert b["cart_review"]["unrelated_product_ids"] == [99]
    assert not b["cart_review"]["order_approved"]
    assert any(m["reason"] == "UNRELATED_CART_ITEMS_PRESENT" for m in b["missing"])
