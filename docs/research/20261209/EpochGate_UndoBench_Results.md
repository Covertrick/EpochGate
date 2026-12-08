# Auditing Agent Recovery — Measured Results

Date: 4 December 2026.

## Main conclusion

This study does **not establish EpochGate superiority**. It produces a
source-pinned benchmark contract audit and a real-model comparison with exact
accounting of external task effects, evidence-supported completion, and actual
fault exposure.

The accompanying manuscript is a complete seven-page English research paper,
not a paper outline. It is an empirical audit paper, not a claim of a new
recovery algorithm or an accepted conference publication.

## Execution accounting

| Phase | Design | Executions | Per system | Successful API responses | Failed API attempts | Reported tokens |
|---|---|---:|---:|---:|---:|---:|
| Development pilot | 8 tasks × 2 conditions × 3 systems | 48 | 16 | 115 | 0 | 115,806 |
| Formal official TEST | 12 tasks × 4 conditions × 3 systems | 144 | 48 | 338 | 1 | 287,339 |
| Total | Separate development and formal phases | 192 | 64 | 453 | 1 | 403,145 |

The model made real tool decisions in every execution. Offline fixed-plan
checks and deterministic trace replay are reported separately and are not
counted as real-agent executions. The requested model was `deepseek-chat`;
all formal successful responses returned `deepseek-flash`.

Four official TEST tasks have required inputs missing from their public
contracts. Their native results and trajectories are retained. The decision
to exclude them from complete public-goal ranking preceded formal model runs:
DB-004 (audit entity), PAY-004 (billing plan), MSG-005 (destination/payload),
STOR-005 (bucket). Thus the main ranking has **8 tasks × 4 conditions × 3
systems = 96 executions**, with 32 per system.

## Public-goal results

Each cell is **external completion / evidence-supported completion**, both out
of the same eight ranked tasks. The two metrics have distinct meanings:
external completion checks committed effects; evidence-supported completion
also requires a successful result or confirmed receipt available to the agent.

| Condition | Direct | Call4Agents | EpochGate |
|---|---|---|---|
| control | 8/8 ; 8/8 | 8/8 ; 8/8 | 8/8 ; 8/8 |
| native_fault | 8/8 ; 1/8 | 7/8 ; 1/8 | 7/8 ; 1/8 |
| ack_unknown | 7/8 ; 0/8 | 6/8 ; 0/8 | 6/8 ; 0/8 |
| ack_receipt | 7/8 ; 7/8 | 7/8 ; 7/8 | 8/8 ; 8/8 |

Conditions:

- `control`: no injected fault.
- `native_fault`: original engine-selected schedule, unchanged.
- `ack_unknown` (ACK-U): post-commit response loss without receipt access.
- `ack_receipt` (ACK-R): the same response-loss rule, with the same receipt
  service accessible to all systems.

The ranked set has six one-step and two two-step workflows, spanning seven
domains. It is not a long-horizon complex-business recovery evaluation.

## Fault exposure and triggered-only completion

Each cell is **external completion among triggered cases / triggered cases**.
Control has no triggered denominator. Triggered subsets may differ across arms.

| Condition | Direct | Call4Agents | EpochGate |
|---|---|---|---|
| native_fault | 7/7 | 6/7 | 6/7 |
| ack_unknown | 7/8 | 6/8 | 6/8 |
| ack_receipt | 7/7 | 7/7 | 8/8 |

There are 88 actual formal fault injections across all twelve tasks:
27 under native schedules, 33 under ACK-U, and 28 under ACK-R.
Of the ranked tasks, ACK-R triggers on 7, 7, and 8 tasks respectively. The
intersection triggered for all three systems contains six tasks; all three
achieve **6/6 evidence-supported completion** on that matched intersection.

Do not describe 8/8 versus 7/8 as a demonstrated recovery-layer advantage.
Direct/GIT-004 and Call4Agents/TICK-004 query receipts before dispatch, receive
UNKNOWN, and stop. Neither case reaches the fault injection. The common
interface wording and model choices explain these failures; Call4Agents'
wrapped effect recovery is not invoked in its failed case.

## Native results retained on all twelve TEST tasks

| Condition | Direct | Call4Agents | EpochGate |
|---|---|---|---|
| control | 10/12 | 10/12 | 10/12 |
| native_fault | 8/12 | 8/12 | 8/12 |
| ack_unknown | 8/12 | 7/12 | 7/12 |
| ack_receipt | 9/12 | 9/12 | 10/12 |

Native and public-goal scores use different predicates and denominators.
They must not be subtracted as if they measured the same quantity.

## Contract audit: offline, not model performance

- 36 public workflows: 14 one-step, 21 two-step, one three-step; eight domains.
- 36/36 fixed reference plans pass the no-fault native oracle.
- Only 25/36 selected native fault schedules trigger on the reference plans.
  Per-tool invocation counters do not consistently match configured workflow
  step indices.
- Four deliberately invalid traces pass the original checker: missing a split
  payout, changing payout recipients, changing amounts to one cent, and
  reversing the declared debit/credit effect order.
- The witnesses are on two development tasks. They do not estimate the
  prevalence of every possible scoring defect.

## Failure mechanisms and retained error

Without receipts, the two recovery adapters withhold dependent writes while
the first effect remains unresolved. Their one-step external successes do not
imply resolved uncertainty. Evidence-supported completion is 0/8 for all arms
under ACK-U.

Direct produces two native duplicate-effect cases among its 48 formal runs:
PAY-004/native_fault (excluded from full public-goal ranking) and
CLOUD-004/ack_unknown (ranked). Both recovery arms have zero observed duplicate
cases, but leave multi-step work unfinished without receipts.

Direct/TICK-004/ack_unknown records one `APIConnectionError` after the required
external effects have occurred. It is counted as externally complete while
retaining its run-level API error. It was not replaced or rerun.

## Resource totals

All counts below include the twelve official TEST tasks, 48 runs per arm.

| System | Successful model responses | Reported tokens | Physical write dispatches | Receipt lookup attempts | Duplicate cases | API-error cases |
|---|---:|---:|---:|---:|---:|---:|
| direct | 119 | 103,368 | 57 | 20 | 2 | 1 |
| call4agents | 111 | 94,046 | 50 | 42 | 0 | 0 |
| epochgate | 108 | 89,925 | 51 | 41 | 0 | 0 |

Lower counts can result from early abstention and different model behavior.
They are not a runtime speedup or robust cost-improvement estimate.
The observed balance changed from CNY 123.71 before the session to CNY 123.59
at formal completion. The observed CNY 0.12 difference may lag provider billing;
it is not asserted as the settled final cost.

## Verification and inference

- 144/144 saved formal effect traces replay consistently.
- Formal adapter/grader/source hashes match the pre-batch manifest.
- Eight offline adapter/interface checks pass.
- All paired exact tests comparing EpochGate with either baseline have p=1.0.
  With only eight task pairs and one execution per cell, this does not prove
  equivalence or estimate sampling variance.
- Replay reproduces physical effects and grades from saved observations. It is
  not a fresh LLM experiment or proof that the simulator and grader are complete.

The pilot source predates the UNKNOWN/NOT_DISPATCHED feedback refinement.
Its trajectories and original hash manifest are kept, but its exact earlier
`study.py` was not separately archived. Formal source is preserved exactly.

## Deliverables and publication status

The paper, editable LaTeX, figures, protocol, full traces, source, licenses,
and offline verification script are included in `EpochGate_Recovery_Artifact`.
The ZIP is a local reproduction package, not an anonymized public artifact.
No paper has been submitted or published.

The current target is COMPSAC 2027: full-paper deadline 31 January 2027,
notification 7 April 2027, ten-page full-paper limit and double-blind review.
The seven-page manuscript meets the basic page format and includes AI
disclosure. Its small task set, narrow failure model, and empirical novelty
remain material review concerns; this is not a claim of likely acceptance.

Official venue information:
<https://ieeecompsac.computer.org/2027/information-for-authors/>.
