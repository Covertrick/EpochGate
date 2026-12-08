"""Export the measured development repair with encrypted task evidence."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
WORKSPACE = REPO.parent
sys.path.insert(0, str(REPO/"packages/runtime/src"))
sys.path.insert(0, str(REPO/"experiments/agent_integration"))
from config import load_config
from epochgate_runtime.goal_bindings import bind_goals, proposal_record
from epochgate_runtime.obligation_proposals import GoalDraft

BASE = Path("/tmp/epochgate-obligation-goal-fix-20261204")
REPAIR = Path("/tmp/epochgate-obligation-goal-fix-repair-20261204")
READS = Path("/tmp/epochgate-obligation-public-reads-r2-20261204")
STAGE = Path("/tmp/epochgate-obligation-fix-export-20261204")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    from appworld.common.constants import PASSWORD, SALT
    from appworld.common.crypto import pack_bundle, bundle_file_list
    rows = {r["slot"]:r for r in json.load((BASE/"drafts.protected.json").open())}
    rows.update({r["slot"]:r for r in json.load((REPAIR/"drafts.protected.json").open())})
    episodes = {e["slot"]:e for e in json.load((BASE/"episodes.protected.json").open())}
    facts = json.load((READS/"public_evidence.protected.json").open())
    expected = {"38":[5,5], "47":[1,3,3], "92":[1,1,1], "144":[2],
                "185":[2], "37":[2], "169":[1], "181":[1]}
    final, reviews, public_rows = [], [], []
    for slot, record in rows.items():
        raw = record["goal_draft"]
        draft = GoalDraft(tuple(raw["goals"]),tuple(raw["unresolved"]))
        goals = [g for g in draft.goals if g["kind"] == "purchase"]
        assert len(goals) == 1
        items = goals[0]["fields"]["items"]
        assert [i["quantity"] for i in items] == expected[slot]
        kinds = {g["kind"] for g in draft.goals}
        if slot in {"47","92"}:
            assert "restore_cart" in kinds and facts[slot]["initial_cart"] is not None
            assert goals[0]["fields"]["payment_preference"] == ("HSBC" if slot=="47" else "Discover")
        if slot in {"144","185"}:
            assert items[0]["size"] == ("extra-small" if slot=="144" else "large")
            assert items[0]["color_preference"] == (["yellow","orange","navy blue"]
                                                     if slot=="144" else ["brown","navy blue","black"])
        if slot == "37":
            assert items[0]["min_rating"] == 3.9 and items[0]["min_reviews"] == 6
            assert sorted((d["quantity"],d["gift_wrap"]) for d in items[0]["destinations"]) == [(1,False),(1,True)]
        if slot in {"38","47","92","169"}:
            assert all(i["destinations"] and i["destinations"][0]["name"] == "home" for i in items)
        if slot == "38":
            assert all(i.get("deadline") for i in items)
        if slot == "169":
            assert "receipt" in kinds
            assert next(g for g in draft.goals if g["kind"]=="receipt")["fields"]["folder"] == "~/bills/"
        if slot == "181":
            assert "wrapping_choice" in kinds
            assert next(g for g in draft.goals if g["kind"]=="wrapping_choice")["fields"]["criterion"] == "minimum_total_cost"
        prior = json.load((Path("/tmp/epochgate-obligation-native-prefix-final-20261204")/
                           f"native_{slot}.protected.json").open())["public_cart"]
        assert facts[slot]["current_cart"] == prior, "Fresh public cart differs from qualified boundary"
        bindings = bind_goals(draft,facts[slot])
        final.append({"slot":slot,"task_id":record["task_id"],**proposal_record(draft,bindings)})
        purchase = next(b for b in bindings if b["kind"]=="purchase")
        bound_count = sum(i["product_id"] is not None for i in purchase["items"])
        public_rows.append({"slot":slot,"goals":len(draft.goals),"item_requirements":len(items),
                            "unique_product_bindings":bound_count,
                            "public_reads":facts[slot]["supplemental_reads"],
                            "missing_fields":sorted({m["field"] for b in bindings for m in b["missing"]}),
                            "cart_matches_prior_public_boundary":True})
        reviews.append({"slot":slot,"task_source_sha256":hashlib.sha256(episodes[slot]["sources"]["task"].encode()).hexdigest(),
                        "quantities_checked":expected[slot],"essential_clauses_checked":sorted(kinds),
                        "assessment":"Essential stated requirements retained; execution readiness is separate.",
                        "public_binding":purchase})
    by_slot = {r["slot"]:r for r in final}
    assert by_slot["37"]["bindings"][0]["items"][0]["product_id"] == 734
    assert by_slot["47"]["bindings"][0]["payment_card_id"] == 411
    assert by_slot["144"]["bindings"][0]["items"][0]["product_id"] == 1121
    assert by_slot["185"]["bindings"][0]["items"][0]["product_id"] == 172
    # Old baseline items must not silently enter the purchase.
    assert all(any(m["reason"]=="UNRELATED_CART_ITEMS_PRESENT" for m in by_slot[s]["bindings"][0]["missing"])
               for s in ["47","92"])
    events = []
    for root in (BASE, REPAIR):
        events.extend(json.loads(s) for s in (root/"model/api_events.jsonl").read_text().splitlines())
    responses = [e for e in events if e["kind"]=="response"]
    reserves = [e for e in events if e["kind"]=="reserve"]
    assert len(responses)==len(reserves)==9 and not any(e["kind"]=="error" for e in events)
    old = json.load((WORKSPACE/"EpochGate_Obligation_Intake_Results_20261204.json").open())
    cost = sum(e["cost_bound_cny"] for e in responses)
    balance_before = json.load((BASE/"balance_before.json").open())["balance_infos"][0]["total_balance"]
    balance_after = json.load((REPAIR/"balance_after.json").open())["balance_infos"][0]["total_balance"]
    api_counts = []
    for root in (Path("/tmp/epochgate-obligation-public-reads-20261204"), READS):
        for slot in rows:
            log = json.load((root/f"reads_{slot}.protected.json").open())["public_api_log"]
            api_counts.append({"revision":root.name,"slot":slot,
                               "setup":sum(r["kind"]=="setup" for r in log),
                               "prefix_replayed":sum(r["kind"]=="prefix_replay" for r in log),
                               "supplemental":sum(r["kind"]=="supplemental_read" for r in log)})
    sources = [REPO/"packages/runtime/src/epochgate_runtime"/n for n in
               ("obligations.py","obligation_adapter.py","obligation_proposals.py","goal_bindings.py")]
    sources += list((REPO/"experiments/obligation_pilot").glob("*.py"))
    sources += [REPO/"experiments/agent_integration/config.py"]
    record = {"date":"2026-12-04","stage":"Automatic intake development repair",
              "unique_tasks":8,"preserved_goals":sum(r["goals"] for r in public_rows),
              "essential_requirement_checks_passed":8,"item_requirements":13,
              "unique_product_bindings":sum(r["unique_product_bindings"] for r in public_rows),
              "new_model_requests":9,"request_denominator":"8 initial task extractions + 1 targeted field repair",
              "cumulative_model_requests":old["physical_model_requests"]+9,
              "real_agent_continuations":0,"formal_runs":0,"installed_live_contracts":0,
              "model":"deepseek-flash","temperature":0,"max_output_tokens":2048,
              "input_tokens":sum(e["usage"]["prompt_tokens"] for e in responses),
              "output_tokens":sum(e["usage"]["completion_tokens"] for e in responses),
              "new_cost_upper_bound_cny":cost,"cumulative_cost_upper_bound_cny":old["cost_upper_bound_cny"]+cost,
              "pilot_cap_cny":3,"new_balance_before_cny":balance_before,"new_balance_after_cny":balance_after,
              "observed_new_balance_decrease_cny":round(float(balance_before)-float(balance_after),2),
              "latest_supplemental_public_reads":sum(r["public_reads"] for r in public_rows),
              "all_repair_supplemental_public_reads":sum(r["supplemental"] for r in api_counts),
              "all_repair_native_prefix_replays":16,"all_repair_api_counts":api_counts,
              "latest_cart_matches_prior_qualified_public_boundary":8,"whole_world_qualified":False,
              "mechanism_checks_passed":53,"existing_durable_checks_passed":10,
              "episodes":public_rows,
              "source_sha256":{str(p.relative_to(WORKSPACE)):sha(p) for p in sources},
              "limits":["Development cases were reused; no formal test.",
                        "The old obligation-proposal count and new goal-retention count measure different objects.",
                        "Entity resolution does not prove execution permission or full task completion.",
                        "Host-reviewed tool semantics and public progress collectors remain required.",
                        "Skipped historical failures do not establish whole-world replay equality."]}
    assert record["preserved_goals"]==12 and record["unique_product_bindings"]==12
    assert record["cumulative_cost_upper_bound_cny"]<3
    assert "53 passed" in Path("/tmp/epochgate-obligation-fix-tests-20261204.log").read_text()
    assert "10 passed" in Path("/tmp/epochgate-obligation-fix-durable-20261204.log").read_text()
    table = "\n".join(f"| {r['slot']} | {r['goals']} | {r['unique_product_bindings']}/{r['item_requirements']} | "
                      f"{r['public_reads']} | {', '.join(r['missing_fields']) or 'None recorded'} |" for r in public_rows)
    report = f"""# EpochGate: Automatic Intake Repair

Development verification — 4 December 2026

## Result

The implementation now preserves task goals before resolving execution parameters.
All **8 reused development tasks retain their essential stated requirements**:
**12 goal drafts, 13 item requirements, and 12 unique product bindings**. The remaining
item has several selector matches and a delivery deadline requiring date validation.
These are intake/grounding results, not task-success scores.

The previous final setting returned no executable-looking proposals. That count
cannot be directly compared with the new goal count: the representations differ.
The repair removes the all-or-nothing dependency between knowing a goal and having
every invocation parameter. It does not automatically approve the drafts.

## Changes

- `PublicProposalClient.goals()` retains quantities, destinations, size/color
  preferences, conditional payment selection, cart restoration, receipt organization
  and wrapping-cost goals, with exact task citations and `UNREVIEWED` status.
- `bind_goals()` resolves public selectors separately and preserves missing fields.
  A present named card resolves its conditional branch. A full matching candidate
  cannot be erased by a model's incomplete-search absence claim.
- The native public collector reads current cart, cards, addresses, orders, date,
  relevant product families/variants and, where requested, file organization or
  wrapping candidates. Credential omission is explicitly labeled.
- Search coverage uses reviewed native source semantics: `search_products` returns
  one representative per product name; `Product.variations` enumerates same-name
  variants. Only relevant sizes/colors are read. Category searches use publicly
  observed product types and bounded pagination. This is a host-reviewed integration,
  not automatic discovery of provider guarantees.
- The runtime supports persistent mutually exclusive phases, fresh observation
  checks, no reopening of retired phases, and no phase change while effects are
  unknown. The adapter accepts transitions only from a host-owned public collector.
- `compile_cart_phase()` requires explicit host review and emits intermediate cart
  targets. It approves neither checkout nor clearing, wrapping, or file writes.
  A reviewed integer-ID encoding now supports native product IDs while rejecting
  booleans, unknown effect flags and unauthorized clearing.
- Candidate occurrence identity cannot transfer between purchase and restoration
  phases; one progress evidence ID cannot authorize two stage transitions.

## Development evidence

**9 real DeepSeek calls = 8 initial extractions + 1 targeted repair**, on 8 distinct
tasks. The first extraction omitted the structured home destination in the receipt
task even though its description retained home delivery. The prompt was corrected,
that one task was re-extracted, and the final merged drafts were checked against
the stated requirements. Original responses are retained, including that omission.

| Slot | Retained goals | Unique product bindings / requirements | Final supplemental reads | Remaining fields |
|---|---:|---:|---:|---|
{table}

All eight final public carts match the prior qualified boundary's public cart.
Whole-world equality remains unqualified because historical failed calls were
omitted; their partial effects in other applications are not ruled out.

The two original concrete abstention errors are resolved. Preference selection also
checks requested quantity, size and every higher-ranked available color: the two
color tasks choose a lower preference only after the higher preferences lack enough
stock. Original cart observations are preserved for both restoration tasks.
Exact task text, identifiers, criterion checks and API responses remain encrypted.

Binding a product and card does not authorize checkout. Both restoration cases still
contain unrelated original cart items; the new diagnostics explicitly withhold
checkout approval and require cart preparation. Other unresolved work includes the
parents' destination, payment choice, deadline validation, confirmed receipt/path
generation and a complete wrapping-cost comparison. A multi-destination purchase
also requires separate reviewed order stages.

## Validation and cost

**53 mechanism checks + 10 existing durable-agent regressions passed.** The 17 new
mechanism cases use synthetic fixtures and test goal retention, public conditions,
phase retirement/restoration, evidence freshness, candidate lineage, native IDs and
unrelated cart contents. They are not model benchmark runs.

Two public-read development revisions ran **16 native prefix replays**. The first
expanded unrelated variants and reached the bounded read limit in color cases;
the second scoped families/variants and used **{record['latest_supplemental_public_reads']}**
supplemental public reads across all eight tasks. Including the first revision,
there were **{record['all_repair_supplemental_public_reads']}** supplemental reads.
Setup/authentication and replay call counts are recorded separately in the JSON.
These counts are not the cost of an Agent continuation.

The 9 model calls used **{record['input_tokens']:,} input + {record['output_tokens']:,}
output tokens**. Their conservative token-price upper bound is **CNY {cost:.6f}**;
including the preceding 24 extraction calls, the cumulative bound is
**CNY {record['cumulative_cost_upper_bound_cny']:.6f}**, below the original **CNY 3**
pilot cap. The account balance changed from **{balance_before} to {balance_after}**
(rounded account-level decrease **CNY {record['observed_new_balance_decrease_cny']:.2f}**).
This is not a per-request invoice. All model inference used the API.

**No live Agent continuation, formal run, or live contract installation was started.**
The repair establishes retained goals, improved public grounding and phase mechanism
behavior. It does not establish recovery success, baseline advantage or a paper result.

## Reproduction

The ZIP freezes the relevant source, full test logs, dependency records and encrypted
model/public API evidence. A configured DeepSeek key is required only to repeat paid
extraction. Reading saved results and running mechanism tests need no model calls.
The pre-repair results and original source corpus remain separate historical evidence.
"""
    STAGE.mkdir(parents=True,exist_ok=True)
    private = STAGE/"protected"
    private.mkdir(exist_ok=True)
    for root in (BASE, REPAIR, Path("/tmp/epochgate-obligation-public-reads-20261204"), READS):
        shutil.copytree(root,private/root.name,dirs_exist_ok=True)
    (private/"final_bindings.json").write_text(json.dumps(final,indent=2))
    (private/"semantic_review.json").write_text(json.dumps(reviews,indent=2))
    (READS/"final_bindings.protected.json").write_text(json.dumps(final,indent=2))
    for p in sources:
        target = STAGE/"source"/p.relative_to(REPO)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy(p,target)
    shutil.copy("/tmp/epochgate-obligation-dev-20261204/test_obligation_binding.py",STAGE/"test_obligation_binding.py")
    shutil.copy(REPO/"packages/runtime/tests/test_durable_agent.py",STAGE/"test_durable_agent.py")
    for name, path in (("qualification.log","/tmp/epochgate-obligation-fix-tests-20261204.log"),
                       ("durable_regression.log","/tmp/epochgate-obligation-fix-durable-20261204.log"),
                       ("first_public_reads.log","/tmp/epochgate-obligation-public-reads-20261204.log"),
                       ("final_public_reads.log","/tmp/epochgate-obligation-public-reads-r2-20261204.log")):
        shutil.copy(path,STAGE/name)
    old_stage = Path("/tmp/epochgate-obligation-intake-export-20261204")
    for name in ("appworld-environment.txt","model-environment.txt","DATA_POLICY.md",
                 "CORPUS_README.md","LICENSE-DATA","source_corpus.bundle"):
        shutil.copy(old_stage/name,STAGE/name)
    (STAGE/"README.md").write_text("""# Inspecting and reproducing this development repair

Read RESULTS.md and results.json first. This is not an Agent success benchmark.
Install the pinned AppWorld-compatible environment listed in the dependency file.
Use appworld.common.crypto.unpack_bundle and AppWorld's distributed constants to
inspect evidence.bundle locally. Extracted task evidence remains protected.

The source/ directory mirrors the relevant EpochGate layout. Merge those files into
a normal checkout to reproduce. A full checkout supplies the existing Queue module.

Mechanism checks, without model calls:

    PYTHONPATH=packages/runtime/src python -m pytest experiments/obligation_pilot/test_goal_intake.py PATH_TO/test_obligation_binding.py packages/runtime/tests/test_durable_agent.py -q

Paid goal extraction (set the cap to the remaining authorized budget):

    python experiments/obligation_pilot/intake.py --corpus CORPUS --native-data NATIVE_ROOT --output OUTPUT --cap REMAINING_CAP --goal-mode

Public evidence collection, using the native AppWorld interpreter:

    python experiments/obligation_pilot/public_reads.py --corpus CORPUS --native-root NATIVE_ROOT --intake OUTPUT --output READ_OUTPUT

The targeted repair used --slots 169 in a separate output directory; saved original
requests remain in the encrypted evidence. The final bindings merge that repaired
goal with the eight saved public-evidence records, without more model calls.

Do not install model output as reviewed execution authority. Phase compilation
requires host review and a public progress collector. These artifacts contain
no live Agent continuation results. Original protected source_corpus.bundle is
provided for data provenance; no protected plaintext is exported in this ZIP.
""")
    (STAGE/"RESULTS.md").write_text(report)
    (STAGE/"results.json").write_text(json.dumps(record,indent=2))
    files = pack_bundle(str(STAGE/"evidence.bundle"),str(STAGE),["protected"],PASSWORD,SALT)
    assert len(bundle_file_list(str(STAGE/"evidence.bundle"),PASSWORD,SALT)) == len(files)
    manifest = {str(p.relative_to(STAGE)):sha(p) for p in STAGE.rglob("*")
                if p.is_file() and "protected" not in p.relative_to(STAGE).parts and p.name!="SHA256SUMS.json"}
    (STAGE/"SHA256SUMS.json").write_text(json.dumps(manifest,indent=2))
    key = load_config().encode()
    dest = WORKSPACE/"EpochGate_Obligation_Intake_Fix_20261204.zip"
    with zipfile.ZipFile(dest,"w",zipfile.ZIP_DEFLATED) as z:
        for p in STAGE.rglob("*"):
            if p.is_file() and "protected" not in p.relative_to(STAGE).parts:
                assert key not in p.read_bytes()
                z.write(p,str(p.relative_to(STAGE)))
    with zipfile.ZipFile(dest) as z:
        assert z.testzip() is None
        assert not any(n.startswith("protected/") for n in z.namelist())
        for name,digest in manifest.items():
            assert hashlib.sha256(z.read(name)).hexdigest()==digest
    (WORKSPACE/"EpochGate_Obligation_Intake_Fix_20261204.md").write_text(report)
    (WORKSPACE/"EpochGate_Obligation_Intake_Fix_20261204.json").write_text(json.dumps(record,indent=2))
    print(json.dumps({"archive":str(dest),"archive_bytes":dest.stat().st_size,
                      "new_requests":len(responses),"retained_goals":record["preserved_goals"],
                      "new_cost_upper_bound_cny":cost,"cumulative_cost_upper_bound_cny":record["cumulative_cost_upper_bound_cny"],
                      "latest_reads":record["latest_supplemental_public_reads"],
                      "encrypted_evidence_files":len(files),"checks":"passed"}))


if __name__ == "__main__":
    main()
