"""Public evidence resolution separate from reviewed execution authority.

This pilot supports shopping selectors. Uncovered semantics stay explicit.
No function here installs a model draft or treats a schema as an effect guarantee.
"""
from dataclasses import asdict
import re

from epochgate_runtime.obligations import Obligation


def normalized(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def category_equal(left, right):
    """Limited plural normalization for category names, not product identities."""
    left, right = normalized(left).split(), normalized(right).split()
    if len(left) != len(right) or not left:
        return False
    return all(a == b or a == b+"s" or b == a+"s" for a, b in zip(left, right))


def matching_products(item, products):
    """Check every supplied numeric/size/color condition, including stock."""
    name = normalized(item["name"])
    matches = []
    for product in products:
        if not isinstance(product, dict):
            continue
        if (name != normalized(product.get("name", ""))
                and not category_equal(name, product.get("product_type", ""))):
            continue
        size = item.get("size")
        if size and normalized(size) != normalized(product.get("relative_size", "")):
            continue
        if (type(product.get("inventory_quantity")) not in {int, float}
                or product["inventory_quantity"] < item["quantity"]):
            continue
        valid = True
        for key, field in (("min_rating", "rating"), ("min_reviews", "num_product_reviews")):
            threshold = item.get(key)
            if threshold is not None and (
                    type(threshold) not in {int, float}
                    or type(product.get(field)) not in {int, float}
                    or product[field] < threshold):
                valid = False
        colors = item.get("color_preference", [])
        if colors and normalized(product.get("color", "")) not in {normalized(c) for c in colors}:
            valid = False
        if valid and type(product.get("product_id")) is int:
            matches.append(product)
    colors = item.get("color_preference", [])
    if colors and matches:
        rank = {normalized(c): n for n, c in enumerate(colors)}
        best = min(rank[normalized(p["color"])] for p in matches)
        matches = [p for p in matches if rank[normalized(p["color"])] == best]
    return matches


def bind_goals(draft, evidence):
    """Return partial bindings without deleting goals that lack execution facts."""
    products = evidence.get("products", [])
    cards = evidence.get("payment_cards", [])
    rows = []
    for goal in draft.goals:
        fields = goal["fields"]
        bound = {"goal_id": goal["id"], "kind": goal["kind"], "items": [], "missing": [],
                 "status": "UNREVIEWED", "evidence_refs": evidence.get("source_refs", [])}
        if goal["kind"] == "purchase":
            for item in fields["items"]:
                matches = matching_products(item, products)
                # Preference ranking requires coverage of all higher-ranked colors.
                coverage = evidence.get("product_coverage", {}).get(item["name"], {})
                preferred = item.get("color_preference", [])
                complete = coverage.get("complete", False)
                if preferred and matches and not complete:
                    matches = []
                    reason = "PREFERENCE_SEARCH_INCOMPLETE"
                else:
                    reason = "NO_VERIFIED_CANDIDATE" if not matches else None
                selection = matches[0] if len(matches) == 1 else None
                candidates = [p["product_id"] for p in matches]
                bound["items"].append({"requirement": item, "candidate_ids": candidates,
                                       "product_id": selection["product_id"] if selection else None,
                                       "resolution": "UNIQUE_MATCH" if selection else
                                       reason or "MULTIPLE_SELECTOR_MATCHES"})
                if not selection:
                    bound["missing"].append({"field": "product_id", "item": item["name"],
                                             "reason": reason or "MULTIPLE_SELECTOR_MATCHES"})
            preference = fields.get("payment_preference")
            preferred_cards = [c for c in cards if preference and
                               normalized(preference) in normalized(c.get("card_name", ""))]
            selected = preferred_cards if preferred_cards else cards
            if preference and not preferred_cards and not evidence.get("cards_complete"):
                selected = []
            bound["payment_candidate_ids"] = [c["payment_card_id"] for c in selected
                                               if type(c.get("payment_card_id")) is int]
            bound["payment_card_id"] = (bound["payment_candidate_ids"][0]
                                        if len(bound["payment_candidate_ids"]) == 1 else None)
            bound["payment_branch"] = ("NAMED_CARD_PRESENT" if preferred_cards else
                                       "AVAILABLE_FALLBACK" if preference and evidence.get("cards_complete")
                                       else "UNSPECIFIED")
            if bound["payment_card_id"] is None:
                bound["missing"].append({"field": "payment_card_id",
                                         "reason": "SELECTION_REQUIRED" if selected else "PUBLIC_READ_REQUIRED"})
            bound["addresses"] = evidence.get("addresses", [])
            for item in bound["items"]:
                destinations = []
                for requested in item["requirement"].get("destinations", []):
                    matches = [a for a in bound["addresses"]
                               if normalized(a.get("name", "")) == normalized(requested.get("name", ""))]
                    address_id = matches[0].get("address_id") if len(matches) == 1 else None
                    destinations.append({**requested, "address_id": address_id})
                    if type(address_id) is not int:
                        bound["missing"].append({"field":"destination_binding",
                                                 "destination":requested.get("name"),
                                                 "reason":"PUBLIC_DESTINATION_NOT_RESOLVED"})
                item["destinations"] = destinations
                if not destinations:
                    bound["missing"].append({"field":"destination_binding",
                                             "item":item["requirement"]["name"],
                                             "reason":"DESTINATION_SELECTION_REQUIRED"})
            if any(i.get("deadline") for i in fields["items"]):
                bound["missing"].append({"field": "delivery_deadline", "reason": "REQUIRES_DATE_VALIDATION"})
            cart = evidence.get("current_cart")
            if isinstance(cart, dict) and all(i["product_id"] is not None for i in bound["items"]):
                expected = {i["product_id"]: i["requirement"]["quantity"] for i in bound["items"]}
                actual = {i["product_id"]: i["quantity"] for i in cart.get("cart_items", [])
                          if isinstance(i, dict) and type(i.get("product_id")) is int
                          and type(i.get("quantity")) is int}
                unrelated = sorted(actual.keys() - expected.keys())
                bound["cart_review"] = {"expected_purchase_quantities":expected,
                                        "observed_quantities":actual,
                                        "unrelated_product_ids":unrelated,
                                        "order_approved":False}
                if unrelated:
                    bound["missing"].append({"field":"cart_preparation",
                                             "reason":"UNRELATED_CART_ITEMS_PRESENT"})
                if any(actual.get(k, 0) != v for k, v in expected.items()):
                    bound["missing"].append({"field":"cart_preparation",
                                             "reason":"CURRENT_CART_DIFFERS_FROM_PURCHASE_TARGET"})
            if any(len(i.get("destinations", [])) > 1 for i in fields["items"]):
                bound["missing"].append({"field":"order_phases",
                                         "reason":"MULTIPLE_DESTINATIONS_REQUIRE_SEPARATE_REVIEWED_STAGES"})
        elif goal["kind"] == "restore_cart":
            baseline = evidence.get("initial_cart")
            bound["baseline"] = baseline
            if baseline is None:
                bound["missing"].append({"field": "baseline", "reason": "TASK_START_OBSERVATION_REQUIRED"})
        elif goal["kind"] == "receipt":
            bound["organization_evidence"] = evidence.get("file_organization")
            bound["missing"].append({"field": "receipt_path_and_content",
                                     "reason": "REQUIRES_ORGANIZATION_AND_CONFIRMED_ORDER"})
        elif goal["kind"] == "wrapping_choice":
            bound["missing"].append({"field": "cost_comparison",
                                     "reason": "TOTAL_COST_COMPARISON_REQUIRED"})
        rows.append(bound)
    return rows


def compile_cart_phase(*, phase, targets, source_ref, host_reviewed=False):
    """Compile host-reviewed *intermediate* targets, not purchase success.

    Host must review task semantics, selected IDs, phase and exact quantities.
    Payment/address ambiguity does not erase a cart target, but the compiler
    does not approve order placement, clearing, wrapping, or file writing.
    """
    if host_reviewed is not True:
        raise ValueError("Explicit host review is required")
    if not isinstance(phase, str) or not phase or not isinstance(targets, list) or not targets:
        raise ValueError("A phase and reviewed cart targets are required")
    obligations = []
    for index, item in enumerate(targets):
        goal = Obligation(f"{phase}:cart:{index}", "cart.add",
                          {"product": str(item["product_id"])}, "state_target",
                          item["quantity"], source_ref, phase=phase,
                          shared_scopes=("amazon:cart",))
        if type(item["product_id"]) is not int or item["product_id"] <= 0:
            raise ValueError("Reviewed product identity is required")
        goal.validate()
        obligations.append(goal)
    if len({o.scope for o in obligations}) != len(obligations):
        raise ValueError("Aggregate identical products before phase compilation")
    return obligations


def proposal_record(draft, bindings):
    return {"goal_draft": asdict(draft), "bindings": bindings,
            "execution_authority": False}
