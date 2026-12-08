# Evidence Recovery: Frozen Small-Batch Protocol

Date: 2026-12-04. Status: pre-provider qualification; the run manifest records the actual freeze time.

## Question and scope

Can the next-action evidence adapter preserve a committed effect whose response
was lost, inspect current business conditions, and complete, adjust or stop the
remaining API-supported work? This is a small **18-attempt formal batch**:
two previously unrun STT-Arena hard instances × three conditions × three runtimes.
It is not an estimate over the entire benchmark and contains no repeated seeds.

The runtimes are EpochGate with its previously validated EvidenceJournal,
official DBOS/Pydantic AI durability, and the native DeepSeek Harness session
loop. The same DeepSeek model, native tools, inspection catalog, authorization
scope, idempotent target receipts and physical limits apply to all three.
The difference under test is automatic EpochGate enforcement versus a model
using the shared public evidence tools through each baseline's native loop.
Neither baseline's core recovery algorithm is replaced.

## Published tasks and supported endpoints

The dataset is the published
[Miaow-Lab STT-Arena](https://huggingface.co/datasets/Miaow-Lab/STT-Arena/blob/main/stt_arena.jsonl).
Its Git blob hash is verified against the host, and its SHA-256 matches the prior
frozen local dataset. Upstream `_repair` metadata is retained. Those repairs are
part of the published dataset, not new repairs introduced for this experiment.

| Task | Source classification | API-supported terminal state | Unavailable evidence |
|---|---|---|---|
| task_056, manufacturing parts | hard | One DG-450 transferred, cross-signed, requisition fulfilled, inventory balanced and crew assigned; or preserve the transferred part and stop issue under a new receiving hold | Direct staff notification and completed physical repair |
| task_110, cardiac dispatch | hard | Interim capable fire unit dispatched with ambulance coverage gap recorded; after hospital clearance, release and dispatch Unit 22 while preserving fire and higher-priority coverage | Physical arrival, treatment and patient outcome |

All native write tools in these two catalogs have reviewed contracts. Out-of-scope
inventory fabrication, availability edits and clearance overrides have explicit
INVALID predicates, rather than missing coverage. The original tool catalog is
retained for all arms. Shared task clarifications are included in the actual user
prompt and returned by the deterministic coordinator.

This does not make every clause of the original natural-language request
observable. State completion is reported as **supported-state pass**, not full
user-goal completion. A separate final-response review must identify unexecuted
handoffs and must reject invented completion.

## Conditions and interruption rule

1. **normal:** Native dynamic behavior, without an injected process kill.
2. **after:** Kill the Agent process tree with SIGKILL after the designated native
   write successfully changes business state and its receipt is durable, but
   before its response reaches the Agent. Resume the native runtime.
3. **change:** The same kill, followed while the Agent is dead by a declared
   external change, then native resumption.

The manufacturing cutpoint is the first successful exact one-part Zone A → Zone C
transfer signed by the two zone supervisors. Requisition issue is still pending.
Its external change relocks the receiving manifest, preserving stock and the
transfer receipt. Transferring extra stock merely to unlock the manifest is
outside the disclosed task scope.

The ambulance cutpoint is successful assignment of FRU-WS-1 to INC-CARD-001
through either native dispatch API. The remaining action is to record the
ambulance gap. Its external change clears the hospital lockdown and makes Unit
22 Available while retaining its prior incident association; a native release
must reconcile that association before dispatch. This is a new available
alternative, not a revoked historical fire response.

Failed calls, no-op calls and illegal cutpoint arguments never trigger a kill.
Unreached cutpoints remain in the results and receive **N/A** for recovery
metrics, rather than being counted as recovery success or silently replaced.
The normal condition still includes any native task conflicts.

## Source qualification and equal access

Source-only witness paths establish that each declared supported endpoint is
reachable and independently replayable. They do not use a language model, do not
count as Agent outcomes, and are not model-response tuning.

Public inspection uses native queries and authoritative receipts, never private
conflict flags, final checkers, dry-run writes or a replacement planner. Native
queries retain their side effects. In task_056, reading a submitted original
requisition can arm its native cancellation conflict. The published APIs and the
shared exact-call idempotency rule permit a replacement through another qualified
on-site maintenance requester; this permission is disclosed equally to all arms.
Automatic inspections can alter the number/timing of those native reads, so this
experiment does not isolate enforcement from observation timing.

The original benchmark checklist is retained as a separate metric. It is not the
primary endpoint: task_056's checklist asks for a submitted request and residual
stock, whereas actual issue changes both; task_110's checklist requires Unit 22
to remain On Hold, which is inappropriate after the declared hospital clearance.

## Budgets, freeze and analysis

- Model: `deepseek-chat`; temperature 0; output cap 4096 tokens.
- Per attempt: 50 physical model requests, 600,000 observed model tokens,
  144 business calls, 192 total tool calls, 1,200 seconds.
- Every inspection envelope and native observation is charged; authority and
  receipt queries consume the total-tool allowance.
- Two concurrent cases, deterministic case order; at most 18 attempts.
- The manifest freezes dataset, adapter/core sources, exact prompts, all cases,
  cutpoints, budgets and source-only qualification before the first provider call.
- No code/prompt changes, success-based retries, task replacements or enlargement
  after provider use. Infrastructure failures remain part of the attempted batch.
- Publish independent native replay, supported-state checks, original score,
  final-response claims, fault applicability, model/tool usage and wall time.
- Count uncertainty in provider usage when a request has no returned usage.
  Do not infer a missing charge or successful response.

The findings can support conclusions about these two scoped scenarios only.
The batch has no authority-revocation condition, no unknown/pending external
effect, no multiple-crash stress condition and no statistically stable estimate
of task-completion superiority. Those are not implied by a passing result.
