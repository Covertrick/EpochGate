"""Bounded native public reads at replayed development recovery boundaries.

No snapshot, hidden evaluator or task-completion label supplies binding facts.
Replay equivalence remains cart-only; omitted failed effects are disclosed.
"""
import argparse
import json
import os
from pathlib import Path
import sys

from intake import redact

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages/runtime/src"))
from epochgate_runtime.goal_bindings import bind_goals, proposal_record, normalized, category_equal
from epochgate_runtime.obligation_proposals import GoalDraft


def collect(episode, goal_record, corpus, output, *, limit=60):
    from appworld import AppWorld
    from freezegun.api import real_perf_counter
    clock = (real_perf_counter,)
    start = clock[0]()
    world = None
    log = []
    tokens = {}
    facts = {"products": [], "payment_cards": [], "addresses": [],
             "cards_complete": False, "product_coverage": {}, "initial_cart": None,
             "source_refs": [], "read_limit": limit, "execution_authority": False}
    try:
        world = AppWorld(episode["task_id"], experiment_name="obligation_reads_"+episode["slot"],
                         load_ground_truth=False)
        passwords = {r["account_name"]:r["password"] for r in world.apis.supervisor.show_account_passwords()}
        log.append({"source_id": "authentication_setup", "api": "supervisor.show_account_passwords",
                    "response": "[OMITTED_CREDENTIALS]", "kind": "setup"})

        def invoke(app, api, arguments, kind):
            args = dict(arguments)
            parameters = {p["name"] for p in world.task.api_docs[app][api]["parameters"]}
            if api == "login" and app in passwords:
                args["password"] = passwords[app]
            for param, auth_app in (("access_token", app), ("file_system_access_token", "file_system")):
                if param in parameters:
                    if auth_app not in tokens:
                        login = world.apis[auth_app].login(
                            username=world.task.supervisor.email, password=passwords[auth_app])
                        tokens[auth_app] = login["access_token"]
                        log.append({"source_id":f"auth_{auth_app}_{len(log)}", "api":auth_app+".login",
                                    "kind":"setup", "response":"[OMITTED_CREDENTIALS]"})
                    args[param] = tokens[auth_app]
            response = world.requester.request(app, api, **args)
            if api == "login":
                tokens[app] = response["access_token"]
                response_for_log = "[OMITTED_CREDENTIALS]"
            else:
                response_for_log = redact(response)
            ref = f"public_{len(log):03d}"
            log.append({"source_id":ref, "api":app+"."+api, "args":redact(args),
                        "response":response_for_log, "kind":kind})
            return response, ref

        calls = [json.loads(s) for s in (corpus/"data/protected/counterfactual/early_calls_main"/
                                        (episode["key"]+".jsonl")).read_text().splitlines()]
        calls = [c for c in calls if c["phase"] in {"prefix", "block"}]
        omitted = []
        wrote_cart = False
        for call in calls:
            if not call["ok"]:
                omitted.append(call["i"])
                continue
            app, api = call["api"].split(".")
            response, ref = invoke(app, api, call["args"], "prefix_replay")
            if app == "amazon" and api == "show_cart" and not wrote_cart and facts["initial_cart"] is None:
                facts["initial_cart"] = redact(response)
                facts["initial_cart_source"] = ref
            if app == "amazon" and api in {"add_product_to_cart", "place_order",
                                           "remove_product_from_cart", "clear_cart"}:
                wrote_cart = True
        read_count = 0

        def read(app, api, **arguments):
            nonlocal read_count
            if read_count >= limit:
                raise ValueError("Supplemental public read limit reached")
            if world.task.api_docs[app][api]["method"] != "GET":
                raise ValueError("Supplemental evidence must use a public GET endpoint")
            read_count += 1
            response, ref = invoke(app, api, arguments, "supplemental_read")
            facts["source_refs"].append(ref)
            return response

        facts["current_cart"] = read("amazon", "show_cart")
        facts["payment_cards"] = redact(read("amazon", "show_payment_cards"))
        facts["cards_complete"] = True
        facts["addresses"] = redact(read("amazon", "show_addresses"))
        facts["supervisor_addresses"] = redact(read("supervisor", "show_addresses"))
        # Boundary orders are evidence for later host review, not proof of task completion.
        facts["orders"] = redact(read("amazon", "show_orders", page_limit=20))
        facts["current_datetime"] = read("phone", "get_current_date_and_time")
        products = {}
        for goal in goal_record.get("goal_draft", {}).get("goals", []):
            if goal["kind"] != "purchase":
                continue
            for item in goal["fields"]["items"]:
                families = {}
                for page in range(3):
                    parameters = {"query": item["name"], "page_limit": 20, "page_index": page}
                    if item.get("size"):
                        parameters["relative_size"] = item["size"]
                    response = read("amazon", "search_products", **parameters)
                    if not isinstance(response, list):
                        raise ValueError("Unexpected public product search response")
                    for product in response:
                        if (isinstance(product, dict) and type(product.get("product_id")) is int
                                and (normalized(product.get("name", "")) == normalized(item["name"])
                                     or category_equal(product.get("product_type", ""), item["name"]))):
                            families[product["product_id"]] = product
                            products[product["product_id"]] = product
                    facts["products"] = list(products.values())
                    if families or len(response) < 20:
                        break
                # Query ranks the catalog and native search returns one representative
                # per name. Scope categories with the observed product_type, and read
                # only relevant variations before declaring preference coverage.
                exact_family = any(normalized(p["name"]) == normalized(item["name"])
                                   for p in families.values())
                category_complete = False
                if families and not exact_family:
                    types = {p["product_type"] for p in families.values()}
                    type_completion = []
                    for product_type in types:
                        exhausted = False
                        for index in range(3):
                            response = read("amazon", "search_products", product_type=product_type,
                                            page_limit=20, page_index=index)
                            for product in response:
                                families[product["product_id"]] = product
                                products[product["product_id"]] = product
                            if len(response) < 20:
                                exhausted = True
                                break
                        type_completion.append(exhausted)
                    category_complete = all(type_completion)
                needed = {v["product_id"] for product in families.values()
                          for v in product.get("variations", [])
                          if type(v.get("product_id")) is int
                          and (not item.get("size") or v.get("relative_size") == item["size"])
                          and (not item.get("color_preference") or
                               normalized(v.get("color")) in {normalized(c) for c in item["color_preference"]})}
                for product_id in sorted(needed - products.keys()):
                    if read_count >= limit:
                        break
                    product = read("amazon", "show_product", product_id=product_id)
                    if isinstance(product, dict) and type(product.get("product_id")) is int:
                        products[product_id] = product
                complete = (exact_family or category_complete) and needed <= products.keys()
                facts["product_coverage"][item["name"]] = {
                    "complete": complete, "pages": page+1, "page_limit": 20,
                    "query": item["name"], "size": item.get("size"),
                    "coverage_basis": "PUBLIC_NAMED_FAMILY_VARIATIONS" if exact_family
                                      else "EXHAUSTED_PUBLIC_PRODUCT_TYPE_PAGES",
                    "required_variation_ids": sorted(needed),
                    "native_semantics": "search_products unique_by(name); Product.variations enumerates same-name products"}
        facts["products"] = list(products.values())
        if any(g["kind"] == "receipt" for g in goal_record.get("goal_draft", {}).get("goals", [])):
            # Endpoint arguments come from the native API contract, not a guessed tool call.
            docs = world.task.api_docs["file_system"].get("show_directory")
            if docs:
                names = {p["name"] for p in docs["parameters"]}
                if "directory_path" in names:
                    facts["file_organization"] = redact(read("file_system", "show_directory",
                                                             directory_path="~/bills/", recursive=True))
        if any(g["kind"] == "wrapping_choice" for g in goal_record.get("goal_draft", {}).get("goals", [])):
            facts["wrapping_candidates"] = redact(read("amazon", "search_products",
                                                       query="gift wrapper", page_limit=20))
        facts.update(status="PUBLIC_READS_COMPLETE", supplemental_reads=read_count,
                     replayed_calls=sum(r["kind"]=="prefix_replay" for r in log),
                     setup_calls=sum(r["kind"]=="setup" for r in log),
                     omitted_failed_rows=omitted, whole_world_qualified=False,
                     note="No failed call was replayed. Other-app partial effects are not qualified.")
    except Exception as exc:
        facts.update(status="PUBLIC_READS_PARTIAL", error_type=type(exc).__name__, error=str(exc)[:200])
    finally:
        facts["seconds"] = round(clock[0]()-start, 3)
        (output/f"reads_{episode['slot']}.protected.json").write_text(json.dumps(
            {"evidence":facts, "public_api_log":log}, indent=2, default=str))
        if world is not None:
            world.close()
    return facts


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--corpus", type=Path, required=True)
    p.add_argument("--native-root", type=Path, required=True)
    p.add_argument("--intake", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    records = {r["slot"]:r for r in json.load((args.intake/"drafts.protected.json").open())}
    os.chdir(args.native_root)
    evidence, enriched = {}, []
    for episode in json.load((args.intake/"episodes.protected.json").open()):
        path = args.output/f"reads_{episode['slot']}.protected.json"
        facts = (json.load(path.open())["evidence"] if path.exists() else
                 collect(episode, records[episode["slot"]], args.corpus, args.output))
        evidence[episode["slot"]] = facts
        record = records[episode["slot"]]
        raw = record.get("goal_draft", {})
        draft = GoalDraft(tuple(raw.get("goals", [])), tuple(raw.get("unresolved", [])))
        enriched.append({"slot":episode["slot"], "task_id":episode["task_id"],
                         **proposal_record(draft, bind_goals(draft, facts))})
        print(json.dumps({"slot":episode["slot"], "status":facts["status"],
                          "reads":facts.get("supplemental_reads"), "products":len(facts["products"]),
                          "error":facts.get("error")}), flush=True)
    (args.output/"public_evidence.protected.json").write_text(json.dumps(evidence, indent=2))
    (args.output/"bindings.protected.json").write_text(json.dumps(enriched, indent=2))


if __name__ == "__main__":
    main()
