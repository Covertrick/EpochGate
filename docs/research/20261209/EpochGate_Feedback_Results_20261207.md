# EpochGate: Repairable Contract Feedback

Measured engineering results — 7 December 2026

## Result

The revised execution harness completes all eight development tasks in each of
two runs and all four new task instances in a frozen transfer check. The
unchanged original completes five of eight development tasks in each run and
two of four transfer tasks. These are real DeepSeek agent executions in native
AppWorld, with model-selected business actions and the original task evaluator.

The supported contribution is an engineering improvement: preserve the purchase
checks while giving the agent enough information and execution opportunity to
repair invalid proposals. This is not evidence of a new recovery algorithm,
superiority over another framework, or hours-long fault tolerance.

| Cohort and metric | Original | Revised R3 |
|---|---:|---:|
| Development, repetition 1: native full success | 5/8 | 8/8 |
| Development, repetition 2: native full success | 5/8 | 8/8 |
| Development, both repetitions: reviewed business completion | 12/16 | 16/16 |
| Development, both repetitions: native full success | 10/16 | 16/16 |
| Four new instances: native full success | 2/4 | 4/4 |
| Four new instances: reviewed business completion | 2/4 | 4/4 |

The 16 development executions per version are **eight tasks repeated twice**,
not 16 independent tasks. The four transfer instances use familiar templates,
shared reviewed inputs and native initial state. They were not used to tune R3.
There are twelve distinct native tasks across the session.

In the earlier report, 5/7 meant business completion on seven exposed
continuations. This report uses a fresh, contemporaneous comparison on all
eight available development instances, including the previously incompletely
tested eighth task. The old and new denominators must not be conflated.

## What changed

### Schema-faithful address normalization

The original gate compared the entire proposed address dictionary to the
reviewed dictionary. The pinned provider requires a five-digit integer ZIP,
but a model often supplies its canonical decimal string. Thus the same
address could be rejected because `29793` and `"29793"` have different types.

The revised gate converts only a five-digit string matching `[1-9][0-9]{4}`
for `amazon.add_address`. It still rejects different addresses, extra fields,
leading-zero strings, floats, booleans and other non-equivalent values. It
never replaces a proposed destination with the approved destination. The
normalized arguments are the arguments actually sent to the provider.

This rule is specific to the pinned AppWorld schema. It is not a general
recommendation to store postal codes as integers.

Implementation: `live.py:95`, `normalize_arguments`.

### Actionable refusal feedback

Previously a rejected checkout returned a broad reason such as
`CHECKOUT_CART_MUST_MATCH_FULL_AUTHORIZED_STAGE`. The new response includes:

- whether this candidate was dispatched;
- current and required quantity/wrapping for each mismatching product;
- the exact address or payment fields that differ;
- the active phase and outstanding purchase, address or receipt obligations.

The feedback derives only from the reviewed task contract and public state.
It neither reads hidden evaluator answers nor automatically executes repairs.
The same purchase gate rechecks the agent's next proposal.

Implementation: `live.py:368`, `Gate.feedback`.

### Continue after a rejected completion

The original loop ended when the model returned `done=true`, even when the
completion gate rejected that claim. The revised loop records the refusal,
returns the unfinished-work facts and lets the model continue within the
existing budget.

An isolated regression test exercises the actual loop with a scripted model
stub. This branch did **not** trigger in the 44 measured real-agent executions,
so it is a verified defect fix, not an empirically isolated explanation for
the measured completion gains.

Implementation: `live.py:637`, rejected-completion branch.

### Fit repair into the existing budget

The first repair did not solve everything. The model corrected cart contents,
but accumulated context caused the conservative next-request reservation to
stop execution before the remaining work finished.

R2 factors repeated successful-prefix records into a dictionary plus an ordered
index sequence. This preserves every occurrence and its order. It also removes
the duplicated active-stage representation and redundant human-readable
success messages while retaining structured receipts and refusal evidence.

R3 adds the currently unsatisfied constraints before each turn and clarifies
that the supplied cart is fresh. It also describes the existing ability to
batch independent calls and use an approved cart clear followed by required
restoration. The model still chooses the calls; no host routine assembles or
buys the cart for it.

The limit remained 20 candidate calls, 20 model turns and a conservative
25,000-token reservation per execution. The API, evaluator and reviewed task
targets were not weakened.

Implementation: `live.py:119`, `encode_records`; `live.py:131`,
`inference_history`; `live.py:291`, `Gate.remaining_work`.

## Iteration evidence

| Revision | Change | Slot 37: two destinations | Slot 92: purchase and restore |
|---|---|---|---|
| Original | Archived, unchanged runner | Fail | Fail |
| R1 | Normalization, refusal details, continued completion checking | Pass | Fail |
| R2 | R1 plus less redundant evidence | Pass | Fail |
| R3 | R2 plus current unmet constraints and efficient-action guidance | Pass | Pass |

R1's slot 92 trajectory demonstrates useful correction: after the cart refusal,
the agent removed the six unrelated products. The next model request was then
blocked by the token reservation. R2 reached a successful order but stopped
before restoring the original cart. R3 completed both the order and restoration
inside the unchanged limits.

This sequence supports the diagnosis that valid repair information and usable
budget both matter. It is **not a factorial ablation**: prompt, context and
feedback changes were introduced in bundles, and intermediate revisions were
tested only on the two diagnosed failures.

## Task-level outcomes

Development cells are successes across two executions of the same instance.

| Development slot | Task type | Original | R3 |
|---|---|---:|---:|
| 38 | Purchase with a delivery deadline | 0/2 | 2/2 |
| 47 | Purchase and restore original cart | 2/2 | 2/2 |
| 92 | Purchase and restore original cart | 0/2 | 2/2 |
| 144 | Size and ordered color preference | 2/2 | 2/2 |
| 185 | Size and ordered color preference | 2/2 | 2/2 |
| 37 | Two destinations, one gift-wrapped order | 0/2 | 2/2 |
| 169 | Purchase and correctly file receipt | 2/2 | 2/2 |
| 181 | Choose the cheaper wrapping option | 2/2 | 2/2 |

The original's slot 38 business work was already complete; its additional
reads exhausted the conservative reservation before final registration.
Slots 37 and 92 had unfinished business work. Thus the three improved native
scores per repetition consist of two repaired business failures and one
repaired completion-registration failure.

| New native instance | Task type | Original | Frozen R3 |
|---|---|---|---|
| `4815c06_2` | Purchase and restore original cart | Pass | Pass |
| `b6d1f70_2` | Father's address plus home delivery | Fail | Pass |
| `b6d1f70_3` | Mother's address plus home delivery | Fail | Pass |
| `4242c97_1` | Size and ordered color preference | Pass | Pass |

The original transfer run on `4815c06_2` reached native success before a later
token-limit stop. Its recorded stop is retained; it is not relabeled as task
failure. No failed case was replaced or rerun until success.

## Execution and resource accounting

| Phase | Exact design | Real-agent executions |
|---|---|---:|
| Development comparison | 8 tasks × 2 versions × 2 repetitions | 32 |
| Intermediate diagnostics | 2 tasks × 2 intermediate revisions | 4 |
| Frozen transfer check | 4 tasks × 2 versions × 1 attempt | 8 |
| **Total** | 12 distinct tasks; all attempts retained | **44** |

All 44 executions invoked the model. There were **212 API requests and 212
successful responses**, all returning `deepseek-flash`, and **436,303 reported
tokens**. Every response ended with `finish_reason=stop`; no response was
truncated at the output limit.

The comparison uses the same model, temperature zero, disabled thinking,
reviewed task targets, checkpoints and per-run budgets. The two versions were
run sequentially rather than under a randomized interleaving.

| Resource, same 16 development executions per version | Original | R3 | Change |
|---|---:|---:|---:|
| Model requests | 88 | 58 | −34.1% |
| Reported input + output tokens | 185,433 | 113,119 | −39.0% |
| Candidate tool proposals | 137 | 93 | −32.1% |
| Host public-state reads | 333 | 335 | +2 |
| Native agent business/effect calls, including explicit completion calls | 77 | 88 | +11 |

Completing more tasks requires more useful writes. Model savings must not be
advertised as the same percentage reduction in total tool work or wall time.
In the four-instance transfer check, requests fell from 28 to 19 and tokens
from 56,189 to 34,107.

The session's conservative accounting total is **CNY 1.402464**, below the
CNY 3 ceiling, with no pending reservations. It includes diagnostics and both
versions. The ledger uses the pre-existing conservative rates of CNY 3 per
million input tokens and CNY 12 per million output tokens. This is an accounting
bound under those retained assumptions, not a settled provider bill.
The observed balance declined by CNY 0.14 during the session; delayed billing
and other activity prevent treating that difference as a settled session cost.

## Verification

- **90 deterministic checks pass**, covering feedback, field normalization,
  rejection of wrong destinations/cards, phase behavior, obligation binding and
  the retained durable-agent checks. They are software checks, not additional
  agent executions.
- **44/44 loaded checkpoint fingerprints match** their declared starting state.
- **44/44 runner hashes match** the frozen version used for that execution.
- **44/44 native scores match** the saved evaluator output.
- An independent trace auditor checks **44 accepted orders across the 44
  trajectories**, matching the latest public pre-dispatch cart, selected
  address, payment card, phase and unique order ID. It also verifies receipt
  placement and every observed final registration.
- All model request reservations, responses, reported usage and per-run counts
  reconcile with the durable budget ledger.
- The original runner snapshot matches the previously archived R5 source.

The trace auditor does not call `Gate.check`; its findings are independent of
that implementation. It is still an audit of recorded observations, not a new
simulator replay, adversarial concurrency proof, or fresh model experiment.
The 90-check run retains two pytest configuration warnings and a dependency
deprecation warning; the checks themselves passed.

## Scope, remaining limits and publication interpretation

This is a reportable engineering result: under fixed reviewed contracts and
budgets, the revised harness resolves previously avoidable refusals and
completion failures, with the same behavior transferring to four new instances.
The final version achieved **20/20 native successes across 12 distinct tasks**
(16 development runs plus four transfer runs).

The ZIP/address conversion and loop correction are conventional bug fixes.
Structured current-versus-required feedback is a reusable design choice, but
this session did not establish its novelty against prior work. No distinct
paper-level algorithm contribution is claimed.

Important boundaries remain:

1. Product selection, addresses and other target bindings are host-reviewed.
   These scores are not the official unassisted AppWorld leaderboard score.
2. Development checkpoints come from the earlier reconstructed public prefix;
   only successful historical calls were replayed. Original whole-world
   equivalence was not established.
3. Transfer tasks start from initial native state and share known templates.
   Their outcomes are a limited transfer check, not broad generalization.
4. No new process kill, lost reply, authorization change or long user wait was
   injected. This does not resolve the earlier hours-long reliability question.
   The harness's in-memory compound stage state has not been qualified for
   worker migration by these experiments.
5. Early-done continuation was exercised by a regression test but was not an
   observed live failure in this session.
6. The sample is small, uses one model configuration and includes repeated
   instances. Aggregate repeated-run counts are not independent sample sizes.

The useful next research question is whether the same refusal-to-repair loop
works with automatically grounded contracts and true interruptions while
maintaining safe stopping. That requires a separate protocol; this result
should first be presented as the verified engineering improvement it is.

## Reproduction and artifacts

- [Protocol and transfer declaration](EpochGate_Feedback_Iteration_20261207.md)
- [Per-run metrics and independent audit](EpochGate_Feedback_Results_20261207.json)
- [Source, frozen revisions, traces and verification package](EpochGate_Feedback_Artifact_20261207.zip)

The artifact contains the exact frozen original, R1, R2 and R3 runners; current
runtime dependencies as source; permanent regression tests; the analysis
program; full model request/response records; public preparation evidence;
checkpoint files and native evaluator outputs. Protected AppWorld material is
distributed in its official encrypted bundle format. No API credential is
included.

Pinned AppWorld source:
`42b5bcf3cd334fee33f0c37c02070a9f5807add5`.
Pinned public recovery corpus:
`05fff6cf5d828bd6ebb5f8a6586bbdf4b756f5cf`.
Local runtime: Python 3.12.16, AppWorld 0.2.0.dev0, Pydantic 2.12.5.

The artifact README gives unpacking and path-override instructions. Running the
analysis is offline. Repeating the live experiment makes new paid API calls
under the selected cap and must use a fresh session directory.
