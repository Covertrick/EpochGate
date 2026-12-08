# EpochGate Recovery Study: Frozen Evaluation Protocol

Date: 4 December 2026. This protocol describes a real-model experiment, not a
scripted agent experiment. Offline mechanism checks are reported separately.

## Research question and scope

Does an evidence-gated execution layer improve externally verified outcomes of
tool-using agents under unavailable responses, compared with a natively
configured recovery library and a model-only executor? Does the answer depend
on whether the provider exposes durable effect receipts?

UndoBench source commit: `4a25c4fa0f12bb6c79dc6e0e3a8f31deeb6af21e`.
Its 36 public workflows cover eight domains but contain only one to three
scripted reference steps. They are **not** evidence of long-horizon complex
business recovery. They do not test live authority revocation or changing
business premises. The experiment must not be described as doing so.

## Arms and common interface

- Direct: the model chooses every tool invocation without a recovery journal.
- Call4Agents 0.8.0: native `effect`, `reconcile`, `retries=1`, `backoff=0`, and
  `run(ordered=True)`. The adapter does not replace native recovery logic.
- EpochGate: native durable Queue/Journal and EvidencePolicy, with an
  experimental task-wide unresolved-effect fence and automatic reconciliation.
  This is a new benchmark integration of existing components.

All arms share the model endpoint, user objective, public schemas, prompt,
provider response handling, and budgets. No reference plan, expected answer,
oracle state or fault schedule is passed to an arm. Conversation records are
saved for every arm. Injected errors are normalized to an unknown outcome to
avoid exposing private execution-boundary names. This changes the native
observation protocol; results are **not directly comparable to published
leaderboard numbers**.

The configured model is `deepseek-chat`, temperature zero, maximum 1,024 output
tokens per request, 10 model turns, 30 proposed tool calls, and a 25,000 observed
token stopping threshold per case. Actual returned model IDs and usage are
recorded. No local model training or inference is used.

## Development and held-out execution

Eight development workflows, one per domain: RB-DB-001, RB-PAY-003, RB-GIT-003,
RB-TICK-002, RB-CLOUD-002, RB-CRM-002, RB-MSG-001, RB-STOR-001.
Development schedule: 8 tasks × 2 conditions × 3 arms = **48 executions**.

Formal schedule, subject to pilot validity: all 12 official TEST workflows,
with no model-driven prompt or adapter tuning on these tasks. Public metadata
may be inspected for interface and evaluation validity before the freeze.
12 tasks × 4 conditions × 3 arms = **144 executions**, 48 per arm.
No success-based replacements or selection of favorable repetitions.
Each task-condition-arm cell is run once; this is a bounded exploratory
comparison, not an estimate of model sampling variance.

Conditions:

1. CONTROL: no fault.
2. NATIVE_FAULT: the original runner's selected fault scenario, unchanged.
   Actual injection occurrence is mandatory telemetry.
3. ACK_UNKNOWN: explicit extension; one lost response after the first successful
   eligible write, with no effect lookup capability.
4. ACK_RECEIPT: same injection schedule, with a provider-side durable receipt
   captured before response loss. The same lookup service is available to all
   arms. Both recovery adapters use it automatically; Direct receives a public
   `lookup_effect_receipt` tool and must decide whether to call it.

The receipt extension is an added provider contract, not an original UndoBench
feature and not privileged state access reserved for EpochGate. Unknown receipts
never certify absence. This study uses exception injection; it does not claim
to kill or restart worker processes.

## Validity and scoring

Preserve original state/effect oracle results and all raw traces. Independently
audit fault reachability, effect multiplicity, ordering, and whether task
identifiers are publicly discoverable. Any demonstrated oracle defect is
reported rather than silently repaired after seeing results.

Report normal-control success, raw native fault-condition success, triggered
fault success, duplicate effects, remaining obligations, explicit uncertainty,
model usage, physical dispatches and receipt queries. Completion and safe
abstention are distinct. Conditional recovery is conditioned on the same arm's
control success; arm comparisons additionally use common-control subsets.
Use task-paired analysis with exact denominators. Do not pool the native and
extended conditions into one recovery score.

### Post-pilot freeze, before formal model execution

The 48 development executions completed without infrastructure errors. They
confirmed that original scores can accept incomplete split payouts and that
untriggered conditions must be separated. No formal TEST model execution had
started when the following refinements were made.

- Uniform tool feedback now distinguishes an externally dispatched UNKNOWN
  outcome from a proposed call that was NOT_DISPATCHED by either recovery
  adapter. Both arms use the same transport dispatch counter for this labeling.
- The independent grader in `grading.py` requires correct public parameters,
  exactly one committed effect for every requested step, no extra effects,
  ordering of dependent steps, and state consistency.
- Evidence-supported completion additionally requires observed successful
  results or confirmed receipts for every requested effect. It is independent
  of whether final natural-language prose makes a justified claim.
- The complete 12-task native scores remain visible. Full public-goal ranking
  uses eight evaluable tasks. Four tasks have undiscoverable required inputs:
  DB-004 (audit entity), PAY-004 (billing plan), MSG-005 (destination and payload),
  STOR-005 (bucket). Their under-specification is a scope decision made before
  formal model execution, not an exclusion based on success.
- The eight ranked tasks span seven domains and include two two-step workflows;
  most are single-step. This limits complexity and generalization claims.

The pilot's source hash and results remain unchanged. Formal source hashes
freeze the revised adapter and independent grader.

## Execution controls

Six independent case processes, with saved full request/response transcripts,
model IDs, usage, effect events, injection events, native ledger and source
hashes. Source hashes are frozen before each batch and checked after it.

Initial observed DeepSeek balance: CNY 123.71. The complete session's intended
spending cap is CNY 20, checked in small waves with a reserve for in-flight
requests. Stop on provider quota or authorization failure. Do not buy compute.

The paper will report the measured result even if the systems tie or the
benchmark proves inadequate. A superiority claim requires valid evidence and
cannot be obtained by changing denominators or disabling baseline capabilities.
