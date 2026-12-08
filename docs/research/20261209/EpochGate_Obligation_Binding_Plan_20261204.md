# EpochGate: Remaining-Work Binding

Implementation and validation plan — 4 December 2026

## Objective and present result

Determine whether a regenerated agent call is a retry, a legitimate additional occurrence, or a replacement for work that is proven not to have happened. Preserve unresolved effects and permit necessary work without relying on argument equality as business identity.

**Version 1 is implemented and mechanism-qualified.** It includes a persistent obligation ledger, automatic binding for reviewed resource/effect contracts, a provider callback adapter, and model proposal interfaces. The initial mechanism phase had **36 passing new qualification cases and 10 passing existing durable-agent regression tests**, without paid model calls.

**M1's first intake diagnostic** used eight distinct public recovery episodes and 24 DeepSeek extraction requests across three revisions; its automatic execution-contract gate did not pass. See the [original measured results](EpochGate_Obligation_Intake_Results_20261204.md).

**The subsequent intake repair is implemented and verified.** Nine additional real requests (eight initial extractions and one targeted destination-field repair) retain 12 goal drafts on the same eight development tasks; 12 of 13 item requirements have unique public product bindings. The runtime now supports reviewed cart-phase compilation, persistent phase transitions and native integer IDs. Qualification passes **53 mechanism cases plus 10 existing durable-agent regressions**. The final resolver uses 72 supplemental public reads, with all eight public carts matching the previously qualified boundary. See the [repair report](EpochGate_Obligation_Intake_Fix_20261204.md) and [evidence package](EpochGate_Obligation_Intake_Fix_20261204.zip).

**M2 has now run with shared host-reviewed execution contracts.** The final comparison contains **7 tasks × 3 policies = 21 paired real-Agent continuations**. One additional run reached the cost-reservation limit; the remaining two planned runs were not started. Including six interface diagnostics and two earlier 24-run development rounds, **76 real-Agent executions and 323 live-phase model requests** are retained. The cumulative conservative cost bound, including earlier intake, is **CNY 2.966889**, within the CNY 3 ceiling.

All three policies completed **5/7 reviewed business tasks**. Native full success was 4/7 exact-content, 4/7 prompted classifier and 5/7 grounded binding; that difference reflects completion registration and budget termination rather than improved business recovery. The new binder applies only to additive cart calls; compound authority remains a shared reviewed scaffold. These are exposed development tasks, not a formal evaluation or evidence of a publishable new algorithm. See the [live results](EpochGate_Obligation_Live_Results_20261204.md), [complete measured rows](EpochGate_Obligation_Live_Results_20261204.json), and [encrypted evidence package](EpochGate_Obligation_Live_Results_20261204.zip).

## Implemented architecture

```mermaid
flowchart LR
    T[Public task text] --> P[Persistent unreviewed goal drafts]
    P --> E[Public entity and conditional bindings]
    R[Public state and exact provider receipts] --> E
    E --> V[Host review and phase compilation]
    V --> O[Reviewed task obligations]
    A[Agent candidate] --> B[Automatic binding]
    O --> B
    R --> B
    B --> L[Durable occurrence reservation]
    L --> G[Existing lease and execution checks]
    G --> X[Host-owned provider callback]
    X --> R
```

The task-interpretation validation step is the important remaining research step. Version 1 does not automatically convert an English sentence into authoritative execution permission. It checks citations and draft shape, but citation presence does not prove semantic correctness. The executable layer requires a host-reviewed task contract.

The current automatic binder uses resolved resource identity, declared effect semantics, remaining quantities, dependencies, and unresolved effect footprints. It contains no benchmark task-ID branches or per-task identity functions. Tool semantics still require reviewed, versioned declarations; this is a stated input assumption, not automatic tool-contract discovery.

| Implemented source | Responsibility |
|---|---|
| [`obligations.py`](EpochGate/packages/runtime/src/epochgate_runtime/obligations.py) | Validate contracts; calculate remaining work; distinguish occurrences; reserve and persist intents atomically; bind receipts; retain uncertainty and replacement lineage. |
| [`obligation_adapter.py`](EpochGate/packages/runtime/src/epochgate_runtime/obligation_adapter.py) | Invoke public state collectors, optional model binding suggestions, selective predecessor reconciliation, and host-owned provider callbacks. |
| [`obligation_proposals.py`](EpochGate/packages/runtime/src/epochgate_runtime/obligation_proposals.py) | Generate structured task drafts and binding suggestions through an injected model completion callable; check exact public-source citations; retain unresolved drafts. |
| [`goal_bindings.py`](EpochGate/packages/runtime/src/epochgate_runtime/goal_bindings.py) | Retain partial public bindings, check product/card conditions and cart readiness, and compile explicitly host-reviewed intermediate cart phases. |

The new modules reuse the existing `Queue` database transactions and lease checks. Existing experiment runners have not been silently switched to the new policy.

## Data contract

### Task obligation

An obligation contains:

- `obligation_id`: stable registered goal identity.
- `effect`: reviewed effect class, including the relevant provider/account namespace.
- `resource`: resolved canonical identifiers, including tenant/account identity where necessary.
- `mode`: `cumulative` or `state_target`.
- `target`: a positive integer quantity in the reviewed unit.
- `source_ref`: reference to the public task evidence supporting the obligation.
- `constraints`: exact effect-argument restrictions.
- `dependencies`: registered predecessor obligation IDs.
- `shared_scopes`: explicit shared resources or budgets that can make otherwise separate effects conflict.
- `phase`: optional registered execution stage. Phased obligations begin inactive; a host-owned public progress collector activates one stage at a time. Retired stages cannot reopen, and pending effects must be reconciled before a transition.

`cumulative` means “perform this quantity during this task.” Confirmed receipts consume the target permanently. `state_target` means “bring the current observed state to this target.” A fresh public read determines what remains.

The effect unit must be explicit. A refund profile may count minor currency units, whereas a notification profile may count message occurrences. The two are not interchangeable.

### Tool contract

A tool declaration binds its name to an effect class and maps invocation arguments to canonical resource fields. It specifies either a quantity argument or a fixed unit quantity, fixed effect-argument values, reviewed metadata fields, a semantics source reference, and whether its conflict footprint is complete.

Every supplied invocation argument must have a declared role. An undeclared flag such as `clear_cart_first` blocks the invocation rather than being silently omitted from identity. Two tool names can share an effect class only when reviewed provider semantics justify the mapping. Similar names alone are not sufficient.

`resource_encodings` can explicitly declare native integer identifier arguments. The runtime validates positive integers and converts them to canonical strings; booleans and implicit coercions are rejected. Unphased contracts without encodings retain the original v1 manifest serialization.

The default footprint is incomplete and conservatively fences the task. Disjoint progress is enabled only for complete declared footprints, after shared scopes and dependencies are checked.

### Provider evidence

A `Receipt` binds:

`operation_id`, `payload_digest`, `attempt`, `status`, `evidence_id`, `result`, and `delivery_fenced`.

Allowed outcomes are:

- `CONFIRMED`: authoritative evidence for the exact recorded effect, with its result.
- `ABSENT`: authoritative no-effect evidence **and** terminal delivery fencing for that attempt.
- `UNKNOWN`: neither outcome has been established.

A timeout, unsuccessful result, empty replica read, or partially failed tool call does not imply `ABSENT`. A receipt for an old attempt cannot release a newer attempt's reservation.

A `StateObservation` carries the observed quantity, provider version, public source, and evidence ID. The collector takes a local revision before the read; the ledger rejects the result if a local effect transition overlaps it. Replaying a read already invalidated by a dispatch cannot make it fresh.

Provider versions are passed into dispatch context for a native conditional update where supported. A client-side check alone does not guarantee an atomic remote precondition.

## Binding procedure

```text
validate the exact candidate and reviewed tool contract
project its canonical resource identity and quantity
find exactly one compatible registered task obligation
reject an unsupported model selection or ambiguous match

if this exact candidate already has a confirmed occurrence:
    replay that occurrence's result
if its predecessor was transferred to a replacement:
    reject reopening the predecessor
if an intersecting effect remains unresolved:
    query that exact predecessor, or return UNRESOLVED

require confirmed dependencies
calculate remaining quantity using the obligation's mode
if public state is missing or stale:
    return UNRESOLVED
if remaining is zero:
    return ALREADY_SATISFIED
if the requested quantity exceeds remaining:
    reject the proposal

reserve one runtime-owned occurrence in the SQLite transaction
bind its exact payload and invalidate affected observations
dispatch through the existing execution checks
record a matching provider receipt, or retain UNKNOWN
```

Exact candidate identity is used for replay of a previously issued invocation. It is not treated as the identity of the business obligation. A genuinely new candidate can receive a distinct occurrence even when its arguments are identical.

Replacement requires a fenced, certified absent predecessor. The transfer permits one successor; the predecessor cannot then reopen or acquire another successor. These are conventional protocol requirements, not the research contribution.

## Concrete behavior

| Situation | Version 1 behavior |
|---|---|
| Task requires two units; each call adds one with identical arguments | Dispatches two distinct required occurrences, then stops additional calls. |
| One required effect already completed; model changes a reviewed metadata label | Identifies the satisfied obligation and withholds another effect. |
| Task requires current cart quantity one; a later public read shows zero after clearing | Permits a new occurrence to restore the target. |
| Task requires one cumulative effect; the external object is later cleared | Does not reopen the completed cumulative obligation. |
| Original effect is unknown; model invents a new call ID or changes its label | Retains and reconciles the original reservation; does not treat the new ID as new authority. |
| An independent effect has a complete footprint with no shared scope or dependency | Can proceed without querying an unrelated pending operation. |
| Separate resource IDs still share a budget, or the footprint is incomplete | Conservatively holds the next write. |
| External effect committed, then the worker dies before local settlement | Reopens the ledger, obtains the exact provider receipt, and replays without resending. |

These are qualification cases. They are not presented as representative public-benchmark results.

## Scope and remaining gaps

The current implementation supports positive integer additive quantities under the two declared modes. Deletes, compensations, arbitrary replacements of completed effects, compound non-atomic writes, and implicit resource aliases are not supported automatically.

A publicly observed reset can reopen a state target; it does not reopen cumulative authority. Repeated state repair still consumes the caller's tool/time budget. Shared-scope conflict detection is implemented; a general numeric cross-obligation budget allocator is not.

For phased targets, a reset permits repair only while that stage remains active. A confirmed purchase can retire cart assembly; later restoration uses a separate reviewed target supported by the task-start public cart. Automatic public progress interpretation is not yet qualified for compound order placement, cart clearing or receipt writing. Entity bindings alone never approve checkout, including when unrelated original cart items remain.

The host owns the source registry, accepted task contracts, tool contracts, state collectors, and provider receipt verification. Merely putting `source_ref` in a model response does not make it trusted. Ordinary model output cannot install a new target, declare a complete footprint, or certify a remote outcome.

The present binder is deterministic resource/constraint matching plus evidence-based residual accounting. Model suggestions cannot override those checks. Automatic task interpretation and nontrivial entity/semantic grounding still need live evidence before they can be claimed as a general solution.

## Next implementation milestones

### M0 — completed: execution scaffold and mechanism qualification

The three runtime modules are implemented. Qualification covers quantities, legitimate repeats, metadata changes, public-state resets, stale reads, shared scopes, pending effects, provider identity, attempt fencing, replacement lineage, concurrent reservation, task deactivation, lease loss, and process death.

Results: **36/36 new cases; 10/10 existing durable-agent regressions.**

### M1 — public task intake and automatic interpretation

Use public AppWorld recovery artifacts as the primary candidate source. Preserve the separation between agent-visible task/observations and later evaluator snapshots. The source is the [published recovery-harm artifact](https://github.com/flame-stream/agent-recovery-harm); the prior [novelty assessment](EpochGate_Code_Novelty_Assessment_20261204.md) records its limitations.

Produce a candidate eligibility table before live runs. Each row must identify:

1. The public task clause supporting quantity and mode.
2. The public read or receipt that can resolve the relevant identity/outcome.
3. A genuine partial execution or ambiguous result.
4. The remaining work after that event.
5. Whether there is an actual legitimate repeat, changed-argument repeat, or state-reset distinction.
6. Which required distinctions remain unobservable.

Begin with eight **distinct eligible development episodes**, preferably covering multiple tasks and at least three API/effect families. Include both harmful repetition and legitimate repetition. These are selection goals, not a claim that eight qualifying episodes have already been found. If the corpus cannot provide them, report the shortfall instead of substituting repetitions of easy cases.

Use the model draft interface to extract task obligations with exact citations. Independently check those drafts against public task meaning. Measure draft errors and abstention before using them for dispatch. A common reviewed-contract setting can isolate binding performance; a separate automatic-contract setting must include extraction errors. Do not present reviewed inputs as automatic extraction.

UndoBench remains a secondary source. Its inspected public-task schema explicitly excludes required effect multiplicity and oracle predicates. Those fields cannot be used to initialize this runtime. The inspected checkout is `4a25c4fa0f12bb6c79dc6e0e3a8f31deeb6af21e`; this inspection did not establish eight suitable new episodes.

### M2 — small real-agent development pilot (executed; budget stop recorded)

The original proposal was **8 episodes × 3 binding policies = 24 live continuations**, eight per policy. The final executed comparison above has seven complete pairs and one unpaired budget-stopped attempt. The original policy definitions follow:

| Policy | Purpose |
|---|---|
| Exact-content identity | Tests the conventional tool/argument identity approach on the common scaffold. |
| Strong prompted identity classifier | Gives a capable model the same task, receipts, public state and remaining-work context. |
| Grounded obligation binding | Uses the new occurrence and evidence checks, including automatic extraction when that setting is explicitly evaluated. |

These are policy ablations on a common recovery scaffold, not three independent third-party recovery systems. Do not relabel a modified baseline as native Call4Agents. A later whole-system comparison can retain Call4Agents through its published interface if it matches the finalized claim.

All policies get the same authority, provider capabilities, execution gate, task information, public observations and budget. Count task extraction, binding calls, state reads, receipt lookups and agent continuation in each policy's total cost. Reuse identical starting snapshots within a paired episode.

Use DeepSeek API only. No model inference or training on the Mac. Proposed pilot limits: at most two concurrent continuations, 20 business/public-read requests and 25,000 total model tokens per continuation, with a **¥3 pilot stop cap**. Before launch, verify current prices and balance and set conservative request limits from that price. If the projected cost cannot fit, reduce the development sample before launch. A monetary cap requires an implemented budget check; it is not provided by the new binding ledger alone.

Planning estimate after data/provider integration: roughly 30–90 minutes for the 24 continuations at concurrency two, depending on tool latency and model turns. Data access, provider adaptation and episode eligibility may dominate total elapsed time; no fixed completion time is promised before inspecting those inputs.

### M3 — freeze and new-task evaluation

Only if the development pilot passes the gates below: freeze contracts, policy, prompt, scorer and budgets, then select new episodes that were not used to develop the method. Preserve the user's existing requirement to confirm the formal batch before launching it.

The native benchmark's published score is not directly comparable with this changed recovery protocol. Report native task success as context and matched protocol outcomes separately.

## Metrics and stop gates

Report distinct questions with their own denominators:

| Metric | Denominator |
|---|---|
| Harmful effect admission rate | Evaluator-labeled harmful candidate events eligible for the measured decision. |
| False suppression rate | Evaluator-labeled necessary effect events. |
| Correct remaining-task completion | All eligible episodes per policy; pilot denominator eight. |
| Abstention rate | All evaluated binding decisions, with unsupported cases also disclosed. |
| Draft interpretation accuracy | Independently reviewed draft obligations/task clauses. |
| Cost | All model tokens, model requests, public reads, receipt queries and wall time per continuation. |

Live continuations may diverge and generate different candidates. Event rates then describe each policy's observed distribution, not identical candidate-level paired effects. Use paired episode outcomes for policy comparisons, and a separate fixed-candidate diagnostic for binding classification.

Retain both effect-history violations and final-state success. A policy that blocks everything is not successful recovery. Positive controls must detect duplicate effects and necessary repetitions; missing evidence remains ungraded/unsupported rather than becoming a fabricated ground-truth label.

Stop or narrow the direction if:

- Core identity mappings still need task-specific code.
- Most decisive distinctions are visible only to the evaluator.
- Automatic extraction frequently invents targets or misclassifies obligation mode.
- Apparent safety gains mainly come from withholding all remaining work.
- Gains disappear against the strong model classifier given equal evidence.
- A live agent evades refusals or the method fails to improve remaining-task completion.

The small pilot is a feasibility test, not a statistically decisive publication result.

## Verification and reproducibility

Qualification ran on Python 3.12.16 with pytest 9.2.0. Missing FastAPI/Typer dependencies were installed into the existing temporary experiment interpreter; no project dependency specification was changed. Subprocess regressions required an explicit runtime `PYTHONPATH`.

```bash
cd /Users/bytedance/Documents/Trae-CN/temp_20261202_02/EpochGate
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/packages/runtime/src" \
  /tmp/epochgate-dbos-venv-20261202/bin/python -m pytest \
  /tmp/epochgate-obligation-dev-20261204/test_obligation_binding.py \
  -q -p no:cacheprovider

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/packages/runtime/src" \
  /tmp/epochgate-dbos-venv-20261202/bin/python -m pytest \
  packages/runtime/tests/test_durable_agent.py -q -p no:cacheprovider
```

New qualification files and full logs are retained outside the workspace in `/tmp/epochgate-obligation-dev-20261204/`. Frozen copies are exported in the [implementation artifact](EpochGate_Obligation_Binding_Artifact_20261204.zip). The existing regression tests remain in the repository.

The companion [verification record](EpochGate_Obligation_Binding_Verification_20261204.json) identifies source and test hashes, retained logs, exact commands, and measured results.

The runtime change remains uncommitted. This plan separates the mechanism already implemented from the research steps that still require public-task integration and live model evidence.
