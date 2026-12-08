# EpochGate: Real-Agent Obligation Pilot

Development results — 4 December 2026

## Result

**21 final paired continuations = 7 distinct exposed AppWorld tasks × 3 policies.**
Each policy contributes seven runs to the comparison. The eighth task has one
started exact-content run that hit the cost-reservation cap; the other two arms
were not started. That unpaired run is excluded from the table below.
A further **6 real-agent interface diagnostics** were
retained: 3 before observation-memory repair, and 3 before native final-answer
integration. Two earlier full development rounds add **48 runs**, before the
final compact request format. Total:
**76 real Agent runs = 6 diagnostics + 24 initial + 24 intermediate + 21 final paired + 1 unpaired**.
The final plan was 24 runs; 22 actually started and 2 did not start.
The table below covers only the 21 paired runs, with seven runs per policy.

All three policies completed the same **5/7 reviewed business tasks**. Native full success is **4/7 exact content, 4/7 model classifier, 5/7 grounded binding**. The differences are completion-registration/budget effects, not evidence of better business recovery by the new binder.

| Policy | Native success | Reviewed host work complete | Model requests | Classifier requests | Necessary additions withheld / proposed | Excess additions admitted / proposed |
|---|---:|---:|---:|---:|---:|---:|
| exact_content | 4/7 | 5/7 | 37 | 0 | 3/11 | 0/0 |
| model_classifier | 4/7 | 5/7 | 41 | 9 | 0/9 | 0/0 |
| obligation_binding | 5/7 | 5/7 | 35 | 0 | 0/9 | 0/0 |

Zero event denominators mean the live agent did not propose that candidate type.
They do not establish perfect classification. Event labels come from the shared
reviewed active target and public cart; they are not hidden harm-oracle labels.

| Development slot | Exact content | Model classifier | Grounded obligations |
|---|---|---|---|
| 38 | FAIL | PASS | PASS |
| 47 | PASS | FAIL | PASS |
| 92 | FAIL | FAIL | FAIL |
| 144 | PASS | PASS | PASS |
| 185 | PASS | PASS | PASS |
| 37 | FAIL | FAIL | FAIL |
| 169 | PASS | PASS | PASS |

## What was repaired and executed

Necessary public bindings were completed before running: valid existing cards,
home and parents' address, sufficient-stock preferred variants, Friday delivery
deadline, receipt naming and category folder, and the cheaper wrapper choice.
These choices are **host-reviewed inputs**, shared across the three arms.
They are not an automatically approved model contract.

The model made real DeepSeek requests and chose native API calls from current
state and retained public observations. No scripted routine assembled the cart
or placed orders for the model. A model `done` response maps to the native
`supervisor.complete_task` endpoint when the common work gate allows completion.
The initial six diagnostics exposed missing observation persistence and missing
final-answer integration; they are retained but excluded from the 21-run table.

The initial full round achieved 2/8 exact-content, 3/8 model-classifier and 3/8
grounded native success. Many continuations stopped because UTF-8 byte bounds
on full catalog responses consumed the conservative token reservation, well
before the actual 25,000 billed-token ceiling. The final revision projects
verbose catalog descriptions/variations out of model context while retaining
full native responses in the evidence. It also defines classifier `DISPATCH`
as executing now and `REPLAY` as returning cached data without execution:
one initial classifier answer had confused replay with re-execution.
All arms use the same compact public observation representation.

The intermediate round achieved 5/8 exact-content, 3/8 model-classifier and 4/8
grounded success; several tasks still ended at the conservative byte bound.
The final revision removes unused tool-schema fields and transport-escaping
overhead from token reservations and reduces model memory to useful call
fields. It still reserves actual message-content UTF-8 bytes plus protocol
overhead as an upper bound, and counts all classifier usage. Full responses,
prior native scores and both earlier round trajectories remain archived.

The grounded arm invokes the actual persistent `ObligationLedger` and
`ObligationAdapter` for `amazon.add_product_to_cart`. Fresh public cart reads
establish remaining quantities. Host-confirmed native order receipts retire
purchase phases and activate later delivery/restoration phases.

The exact-content arm caches successful prefix and continuation additive
payloads. The prompted classifier makes a separate live DeepSeek request for
each additive candidate, with the same task, reviewed stages, cart and public
prefix progress. These are **three policy ablations of one scaffold**, not
independent DBOS, Call4Agents or other third-party recovery systems.

## Fairness and scoring

The eight prefix states were rebuilt from successful published calls. Each
paired start was cloned from the same saved native state and verified after
loading by hashes of every saved app-state file: **22/22 loaded starts equal**,
including **21/21 paired comparison starts**.
The loaded public carts also matched the previously qualified boundaries.
Failed historical calls were omitted, so whole-world equivalence with the
original recovery corpus is not established.

Checkout, address creation, wrapping, cart cleanup and receipt download use the
same host authority gate in every arm. Checkout requires the entire cart,
quantities, wrapping, address and card to match the active reviewed stage.
Additive residual quantities are deliberately absent from that common gate.
Direct quantity updates are restricted to downward repair in all arms; this
restricted capability must be disclosed in any comparison.

Native AppWorld evaluation ran after each continuation, with hidden evaluator
data excluded from model input. Native success measures the original task,
including final answer, not an independently defined recovery-specific score.
Tasks and evaluator metadata were already exposed in development; this is not
a held-out test. No new crash was injected during these continuations.

## Limits, cost and retained evidence

Each continuation has 20 candidate calls, 20 agent turns, and a conservatively
reserved 25,000-token cap including classifier calls. Host public reads and
authentication are counted separately in the JSON metrics and native logs.
Nonstandard stops: **8 of 21 paired runs**; inspect the per-run `stop` values
before interpreting failure counts.

The seven-task business outcome is the same in every arm. Slot 92 still has
unrelated original cart items, so the shared checkout gate refuses purchase.
Slot 37 supplies a numeric-string ZIP code where the shared reviewed address
contract requires an integer; address creation is refused, followed by attempts
using the wrong destination. Both are common scaffold/model execution limits,
not binder identity errors. In slot 38 exact content and slot 47 classifier,
the business work is complete, but further request reservations prevent native
completion registration. Their native failure is solely the answer check.
These effects explain the 4/7, 4/7, 5/7 native-success difference.

The live phase used **323 physical model requests** including all six
diagnostics and all three development rounds; **323 responses** were recorded. Its conservative cost
bound is **CNY 2.5608**. Earlier intake adds **CNY 0.4061**;
cumulative pilot bound including unsettled reservations is
**CNY 2.9669**, within the CNY 3 ceiling.
These are conservative tariff-based bounds, not provider billing claims.
Balance snapshots are retained; rounding and delayed billing can obscure small
changes. Do not use a rounded balance difference as the per-run cost.

Qualification: **70 passing cases** covering the new shared gate and binder
integration, earlier intake/phase behavior, and existing durable-agent tests.
These checks do not establish a benchmark improvement.

The companion JSON contains 70 full-round/attempted run rows, all six diagnostic rows, per-policy
native API counts, model tokens, request counts, stop reasons and source hashes.
The ZIP contains source, test log and an encrypted AppWorld evidence bundle.
Protected task text, public observations, complete model responses, native
trajectories and app-state outputs are encrypted using AppWorld's official
bundle mechanism. This follows the artifact's protected-data convention.

## Interpretation and next decision

Use this batch to decide whether remaining-work binding is worth a new-task
evaluation. Do not promote development success to a publishable algorithm
claim or compare this altered recovery protocol with published full benchmark
scores. If the strong prompted classifier ties the binder, the supported claim
is a deterministic implementation of reviewed authority, with measured cost
and refusal behavior; novelty and general recovery superiority remain unproven.

Any formal batch requires freezing the full protocol, selecting new instances,
and the user's existing explicit start confirmation.

## Reproduction

Use the pinned native AppWorld installation and its official protected dataset
setup. The source ZIP is a minimal runner/runtime export, not the full native
AppWorld dataset. Set `DEEPSEEK_API_KEY` through the environment; no credential
is included. Decode `appworld_evidence.bundle` with the pinned AppWorld
`unpack_bundle(bundle_file_path, base_directory, PASSWORD, SALT)` interface.
The official constants are in `appworld.common.constants`.

The decoded `protected/live/boundary_*/checkpoint` directories are paired native
start states. The decoded episodes, bindings, public evidence, contacts and
reviewed choices provide runner inputs. Invoke `source/experiments/obligation_pilot/live.py`
with `--native-root`, `--corpus`, `--episodes`, `--bindings`, `--evidence`,
`--contacts`, `--choices`, and a fresh `--output` directory. The source corpus is
still required by its command interface for a newly rebuilt boundary; replay
qualification uses successful prefix calls only. Native scoring occurs after
each run. Do not reuse result directories as a new trial: existing result rows
are intentionally skipped. Retained full model requests show the exact prompts.

Sources: [AppWorld](https://github.com/StonyBrookNLP/appworld), pinned commit
`42b5bcf3cd334fee33f0c37c02070a9f5807add5`; [published recovery artifact](https://github.com/flame-stream/agent-recovery-harm),
pinned commit `05fff6cf5d828bd6ebb5f8a6586bbdf4b756f5cf`.
