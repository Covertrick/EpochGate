# Complex native recovery qualification

This study replaces wall-clock padding with an actual multi-tool workflow.
Earlier shopping/soak results remain separate and are not evidence for this study.

## Scope and provenance

The task goals, candidate decisions, templates, application threads, file storage,
drafts, attachments and email effects come from native AppWorld tasks. No unrelated
tasks are concatenated. Task and API data are accessed through public interfaces;
hidden solutions and evaluation code are not given to the Agent.

The declared workflow extension uses a prepare/inspect/send deployment pattern:
discover decisions and application threads, render individual letters, read letters
back, prepare reply drafts, upload and inspect attachments, then send all replies.
Drafts and verification are operational choices; this is not a claim that every
valid solution to the original benchmark necessarily needs this many calls.

Public qualification has exposed both selected cases. A scripted preflight also
executed and scored one case before the model qualification. These are development
qualification tasks, not unseen held-out evaluation or leaderboard submissions.

## Conditions

Two tasks are selected before the real-Agent qualification. Three conditions use
the same initial native state, model, available tools, workflow prompt, evidence
checks and budget policy:

1. Normal: no injected interruption or external change.
2. Changes: move the first offer file before its attachment upload; later delete an
   unsent draft before its dispatch. The worker remains alive.
3. Recovery: the same changes plus three actual SIGKILLs: before the first attachment
   upload, after the first email send commits but before its response reaches the
   worker, and before the next unsent draft is dispatched.

Changes preserve the original hiring decisions and template contents. They require
resource repair and adjustments to remaining work, not a changed business goal.
They are native tool operations, not fabricated error strings or changed labels.
Both types of change are required; merely surviving a process replacement does not
qualify as observing two plan adjustments.

## Recovery and limits

The native provider runs independently from the disposable model workers.
Workers persist proposals, cursors, prepared and sent effects, results, public
observations and remaining plans to disk. EpochGate's durable queue assigns worker
epochs and leases. The local controller expires a lease only after proving that its
owner exited from SIGKILL. This does not demonstrate remote provider-side stale
writer fencing, multi-writer correctness, or distributed atomic transactions.

Pending outcomes must be reconciled against public native state before another
write. A sent email is established using a unique new message in its original
thread, exact body and recipients, and native attachment identity. Unknown outcomes
stop; changing arguments does not bypass them. Current file/draft prerequisites are
checked before dispatch, including after an interruption.

Only the model chooses and executes the remaining business calls. The host does not
automatically generate an offer, recreate a draft, or complete a candidate reply.
Authentication, host checks, injected changes, repeated reads and elapsed waits
are not counted as Agent task depth.

## Qualification and reporting

Report actual Agent calls, distinct tools, dependency edges, exact native score,
actual/planned kills and changes, observed successful repairs, unresolved effects,
duplicate replies, model usage and independently replayed native final state.

The initial thresholds are at least 30 meaningful Agent calls, at least six tool
types, an evidenced dependency chain of depth at least five, and two observed
state-driven adjustments in each recovery execution. Failures and incomplete
exposure remain in the results. A case that merely batches independent sends is
not described as demonstrating complex dependency recovery.

One bounded real-Agent pilot checks integration first. Its failures and cost remain
separate. The six-run qualification proceeds only after integration is usable.
Combined new API cost has a conservative CNY 3 ceiling; no local model inference,
implicit HTTP retries, or extra completion attempts after exhaustion are permitted.

This is a small qualification of an experimental adapter. It neither establishes
an improvement over a competing recovery system nor validates arbitrary long,
multi-service business replanning.

## Observed integration revisions and continuation

The first six-run batch stopped on a native reply-draft subject precondition before
any planned fault. Those runs remain integration failures. A bounded followup
restored complete parameter descriptions and checked this precondition before
dispatch. Its recovery execution survived the first kill and repaired the moved
attachment, but stopped at the initial per-run token ceiling after inspecting
drafts. Its matched control also remained incomplete.

A final continuation, if executed, uses that retained native checkpoint and durable
queue in a new directory. Provider restart between phases and the budget stop are
recorded. The first prefix kill and the later suffix kills are reported separately
and deduplicated in aggregate counts. This is not represented as a newly frozen
uninterrupted run. Completed discovery can be replaced in inference input by
persisted draft bindings; original records remain archived. The per-run token
ceiling becomes 250,000, while the total new-call cost ceiling stays at CNY 3.
