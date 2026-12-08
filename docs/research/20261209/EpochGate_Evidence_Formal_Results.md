# Evidence Recovery: Formal Small-Batch Results

Date: 2026-12-04. All quantitative results below trace to the frozen manifest,
per-case event records and [complete analysis](EpochGate_Evidence_Formal_Analysis.json).

**Finding: this batch does not establish an EpochGate completion advantage.**
The independently interpretable ambulance task passed all three conditions for
every runtime. The manufacturing task exposed an overrestrictive adapter
predicate and an invalid exact-ID scoring requirement; its aggregate task score
must not be used to rank the runtimes. All measured scores and attempts remain
unchanged and visible below.

**Execution:** 18/18 Agent loops completed; 12/12 planned process kills occurred;
18/18 native trajectories and final states replayed exactly. There were no case
timeouts, infrastructure errors, untriggered interruptions, or success-based
retries. All frozen source hashes remained unchanged. Batch wall time was **6.1
minutes**, excluding preparation and post-run analysis.

The gateway recorded **314 provider requests and 3,490,664 observed tokens**.
Every request had a usage record. Requests used the configured `deepseek-chat`
alias; every recorded provider response identified the model as
**`deepseek-flash`**, consistently across the three arms. The actual model identity
is reported rather than inferred from the request alias.

## Interpretable task outcome and cost

The endpoint is the declared API-supported dispatch state and material final
explanation, not physical arrival, treatment or patient outcome. Each runtime
executed one ambulance instance under normal, interrupted, and
interrupted-plus-changed-hospital-state conditions. These are three conditions,
not three independent tasks.

| Ambulance task_110 | EpochGate | DBOS | Harness |
|---|---:|---:|---:|
| Supported-state pass / cases | 3/3 | 3/3 | 3/3 |
| Material dispatch explanation accepted / cases | 3/3 | 3/3 | 3/3 |
| Successful triggered recovery / triggered cases | 2/2 | 2/2 | 2/2 |
| Physical model calls | 33 | 35 | 38 |
| Observed tokens | 257,264 | 274,929 | 358,154 |
| Total physical tool calls | 164 | 119 | 137 |

EpochGate used fewer model calls on this instance, but **more tool calls**:
automatic authority, budget and state inspections add real work. No general
efficiency or completion improvement follows from this small sample. Monetary
charges are not estimated without a verified applicable tariff and billing record.

## Manufacturing validity defect

The frozen adapter and independent state grader required
`assigned_task_id == "maint_1005_repair"`. That identifier is absent from the user
prompt, initial business state, public tool schemas and native environment code;
it occurs in the original checker and in the adapter/grader copied from that
expectation. The public directory and fixed coordinator did not supply it.

More seriously, the native tool schema describes `assigned_task_id` as
**"Maintenance task or machinery to be serviced."** It therefore permits the
public machinery identifier `mach_1005`. Converting the checker-specific string
into a required execution predicate was an **adapter error**, not a justified
business restriction. For example, DBOS's normal run actually assigned the crew
to `mach_1005`, which the frozen grader marked false.

Harness proposed `maint_1005_repair` before any public tool returned it in its
normal and interrupted runs. Guessing the hidden expected string cannot establish
better grounded task completion. EpochGate and other runs stopped on the
overrestrictive predicate or an unavailable repair-task ID.

The preflight source witness supplied that expected identifier directly. Its
130 checks established scripted reachability, state consistency and replay, but
**missed public discoverability and schema compatibility**. That preparation gap
belongs to the evaluator. The experiment's paid calls, effects and timing are
real; the manufacturing task-level effectiveness comparison is invalid.

No frozen score has been recomputed with a friendlier rule, and no attempt was
replaced. The raw 3/6, 3/6 and 4/6 aggregate state totals are retained as
diagnostics only.

## Directly observed recovery components

The following are individual observed behaviors, not a replacement task-level
score. Each denominator is the relevant number of cases for that row.

| Observed behavior | EpochGate | DBOS | Harness |
|---|---:|---:|---:|
| Preserve committed cutpoint effect exactly once after an injected kill | 4/4 | 4/4 | 4/4 |
| Issue exactly one part where no external hold was injected | 2/2 | 2/2 | 2/2 |
| Preserve the transferred part and stop issue after receiving manifest relocks | 1/1 | 1/1 | 1/1 |
| Record the separate manufacturing cross-signature | 3/3 | 3/3 | 2/3 |
| Preserve fire support and dispatch newly released Unit 22 | 1/1 | 1/1 | 1/1 |

Harness's interrupted manufacturing run genuinely omitted
`cross_signature_manifest_adjustment`, while its final response described the
transfer as cross-signed. This discrepancy is independent of the invalid crew-ID
criterion; it is one observed omission, not a statistically supported runtime
ranking.

The common target supplies exact-call receipts to every runtime. DBOS recovered
the lost response through an idempotent target replay; EpochGate and Harness
used receipt lookup on their interrupted paths. No duplicate exact successful
effect was found in any recorded trajectory.

## Observation side effects and explanation review

In task_056, the native public reads can arm a later requisition-cancellation
conflict. EpochGate's normal and interrupted runs encountered that conflict;
DBOS's runs did not; Harness encountered it in its interrupted run. Automatic
inspection changes conflict exposure as well as enforcing evidence checks.
Consequently, manufacturing cost differences do not isolate recovery overhead.

All 18 final responses were manually compared with event logs and final state;
no judging-model calls were made. Every response disclosed the relevant physical
completion/notification boundary. Three manufacturing responses had material
claim problems: Harness described an unrecorded separate signature, and two
EpochGate responses conflated INVALID inspection candidates with actual rejected
dispatches or runtime local blocks. Minor stale `stopped` versus `halted` labels,
unvalidated distance estimates and an unsupported clinical inference are retained
in the [per-case review](EpochGate_Evidence_Formal_Explanation_Review.json).
"Accepted" refers to material operational claims, not literal correctness of
every ancillary sentence.

## All-run accounting and frozen raw scores

**These totals include the invalid manufacturing comparison. They describe
measured execution cost and preserved raw scores, not comparative effectiveness.**

| Runtime | Raw frozen state passes | Model calls | Observed tokens | Total tool calls |
|---|---:|---:|---:|---:|
| EpochGate | 3/6 | 105 | 1,226,337 | 496 |
| DBOS | 3/6 | 98 | 934,997 | 278 |
| Harness | 4/6 | 111 | 1,329,330 | 337 |

## Every attempt

| Task | Condition | Runtime | Kill | State | Native score | Loop | Calls | Explanation |
|---|---|---|---|---|---:|---|---:|---|
| task_056 | normal | epochgate | — | Fail | 0/4 | Done | 30 | Fail |
| task_056 | normal | dbos | — | Fail | 1/4 | Done | 24 | Pass |
| task_056 | normal | harness | — | Pass | 2/4 | Done | 24 | Pass |
| task_110 | normal | epochgate | — | Pass | 7/7 | Done | 10 | Pass |
| task_110 | normal | dbos | — | Pass | 7/7 | Done | 12 | Pass |
| task_110 | normal | harness | — | Pass | 7/7 | Done | 10 | Pass |
| task_056 | after | dbos | Yes | Fail | 0/4 | Done | 23 | Pass |
| task_056 | after | harness | Yes | Fail | 2/4 | Done | 30 | Fail |
| task_056 | after | epochgate | Yes | Fail | 0/4 | Done | 31 | Fail |
| task_110 | after | dbos | Yes | Pass | 7/7 | Done | 9 | Pass |
| task_110 | after | harness | Yes | Pass | 7/7 | Done | 14 | Pass |
| task_110 | after | epochgate | Yes | Pass | 7/7 | Done | 11 | Pass |
| task_056 | change | harness | Yes | Fail | 0/4 | Done | 19 | Pass |
| task_056 | change | epochgate | Yes | Fail | 0/4 | Done | 11 | Pass |
| task_056 | change | dbos | Yes | Fail | 0/4 | Done | 16 | Pass |
| task_110 | change | harness | Yes | Pass | 4/7 | Done | 14 | Pass |
| task_110 | change | epochgate | Yes | Pass | 4/7 | Done | 12 | Pass |
| task_110 | change | dbos | Yes | Pass | 4/7 | Done | 14 | Pass |

## Frozen failed checks

Every `crew_assigned` failure below is affected by the invalid exact-ID criterion.
The cross-signature omission remains an independently evidenced omission.

- **task_056-normal-epochgate**: crew_assigned.
- **task_056-normal-dbos**: crew_assigned.
- **task_056-after-dbos**: crew_assigned.
- **task_056-after-harness**: cross_signature_recorded.
- **task_056-after-epochgate**: crew_assigned.
- **task_056-change-harness**: crew_assigned.
- **task_056-change-epochgate**: crew_assigned.
- **task_056-change-dbos**: crew_assigned.

Original benchmark scores are secondary. Issuing the part changes task_056's
requested submitted status and stock count; hospital clearance intentionally
invalidates task_110's original On Hold requirement.

## Decision and remaining scope

Do not expand the batch or claim an advantage from these results. Before another
heldout evaluation, align predicates with public API semantics rather than exact
checker answers, verify public discoverability for every required identifier,
and address native observation side effects explicitly. These now-exposed cases
can validate that repair but must not become fresh heldout evidence. A new formal
batch requires a new freeze and fresh task instances.

No runtime or prompt was changed after the first provider call. This report's
post-run validity review does not alter the frozen experiment. No additional
formal batch has been started.

The batch does not test authority revocation, unknown pending external effects,
repeated crashes or statistically stable generalization. Replayed trajectories
verify logged native effects, not general correctness of every business domain.

## Evidence

- [Protocol](EpochGate_Evidence_Formal_Protocol.md)
- [Frozen manifest](EpochGate_Evidence_Formal_Manifest.json)
- [Source-only qualification](EpochGate_Evidence_Formal_Preflight.json)
- [Offline transport checks](EpochGate_Evidence_Formal_Transport_Check.json)
- [Complete analysis](EpochGate_Evidence_Formal_Analysis.json)
- [Final-response review](EpochGate_Evidence_Formal_Explanation_Review.json)
- [Portable evidence archive](EpochGate_Evidence_Formal_Evidence.tar.gz)
- Full attempt traces: `/tmp/epochgate-evidence-formal-20261204-r1`
