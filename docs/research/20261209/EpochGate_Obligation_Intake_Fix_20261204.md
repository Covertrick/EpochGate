# EpochGate: Automatic Intake Repair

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
| 38 | 1 | 1/2 | 10 | delivery_deadline, payment_card_id, product_id |
| 47 | 2 | 3/3 | 9 | cart_preparation |
| 92 | 2 | 3/3 | 9 | cart_preparation |
| 144 | 1 | 1/1 | 10 | cart_preparation, destination_binding, payment_card_id |
| 185 | 1 | 1/1 | 10 | cart_preparation, destination_binding, payment_card_id |
| 37 | 1 | 1/1 | 8 | cart_preparation, destination_binding, order_phases, payment_card_id |
| 169 | 2 | 1/1 | 8 | payment_card_id, receipt_path_and_content |
| 181 | 2 | 1/1 | 8 | cost_comparison, destination_binding, payment_card_id |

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
the second scoped families/variants and used **72**
supplemental public reads across all eight tasks. Including the first revision,
there were **287** supplemental reads.
Setup/authentication and replay call counts are recorded separately in the JSON.
These counts are not the cost of an Agent continuation.

The 9 model calls used **4,849 input + 3,261
output tokens**. Their conservative token-price upper bound is **CNY 0.053679**;
including the preceding 24 extraction calls, the cumulative bound is
**CNY 0.406080**, below the original **CNY 3**
pilot cap. The account balance changed from **123.16 to 123.16**
(rounded account-level decrease **CNY 0.00**).
This is not a per-request invoice. All model inference used the API.

**No live Agent continuation, formal run, or live contract installation was started.**
The repair establishes retained goals, improved public grounding and phase mechanism
behavior. It does not establish recovery success, baseline advantage or a paper result.

## Reproduction

The ZIP freezes the relevant source, full test logs, dependency records and encrypted
model/public API evidence. A configured DeepSeek key is required only to repeat paid
extraction. Reading saved results and running mechanism tests need no model calls.
The pre-repair results and original source corpus remain separate historical evidence.
