# Process-interruption and long-lived workflow qualification

## Question and scope

Can the current reviewed shopping adapter resume in a new process from durable
state after an interrupted native AppWorld operation, without losing progress
or duplicating business effects? This is an engineering qualification of the
existing adapter. It does not establish a new recovery algorithm, superiority
over another system, or general competence on arbitrary long tasks.

All tasks have been exposed during earlier development. Product selection,
destinations, payment choices and stage contracts are host-reviewed inputs.
The model still chooses the API calls; no script automatically buys products
or restores the cart.

## Fixed batch

Six public task instances (`4815c06_3`, `4815c06_1`, `b6d1f70_1`,
`1b2bae9_1`, `4815c06_2`, `b6d1f70_2`) cover cart restoration, purchases to
two destinations with gift wrapping, and receipt filing. They represent three
task templates, not six independent domains. Three start at retained public
recovery checkpoints and three start from native initial checkpoints. The
receipt-filing task starts before cart preparation, ensuring its additive
cutpoint is reachable.

Each instance runs once under each of four conditions, for 24 executions:

| Condition | Required failure exposure |
|---|---|
| Normal | No process interruption |
| Before a write | Kill after durable intent, before sending the first write |
| Lost checkout response | Native checkout commits and saves; kill before the worker receives its response |
| Repeated replacement | Kill before the first write, after the first additive cart effect, and after checkout commits |

The planned batch contains 30 SIGKILL events. A failed run or a missed
cutpoint stays in the denominator. Preflight runs are retained separately.
The first preflight recovered checkout but then exhausted its token threshold
after repeated receipt-argument refusals: the new process runner had omitted
the existing receipt repair feedback. That feedback was restored before the
batch freeze. No failed batch run is silently replaced.

## Long-lived workflow

A separate run uses the public cart-restoration task `4815c06_2`, with two
explicit test-environment release timers: checkout becomes eligible after
one real hour; dependent cart restoration becomes eligible after two real
hours. The original business operations and their dependencies are preserved.
These timers are a declared workflow extension, not a native AppWorld feature
or evidence of two hours of reasoning.

Five interruptions are scheduled: before a write, after an addition, while
waiting for checkout release, after checkout commits, and while waiting for
dependent restoration release. Original deadlines persist across replacement.
Elapsed time, waiting time, model time and actual API work are reported
separately. Waiting does not increase the task's reasoning complexity.

## Recovery contract

The business simulator runs in an independent provider process. It executes
native APIs and saves state after each write. The controller kills only the
Agent worker, verifies its SIGKILL exit status and the provider's continued
existence, expires the dead worker's local lease, and launches a new PID.
This tests replacement on one machine. Provider failure, machine failure,
network partitions, concurrent users and a still-running stale worker are
outside the tested fault model.

Worker state includes stage progress, orders, receipts, model proposal and
cursor, operation intent/status/result, and cumulative counters. A separate
SQLite obligation ledger retains additive-operation binding and phase state.
Atomic file replacement and fsync protect checkpoints.

The worker receives only normal public APIs. The provider does not offer a
new idempotency-key endpoint or a hidden receipt lookup. Lost checkout results
are established by complete public order enumeration, set difference, exact
items, quantities, wrapping, destination and payment. Lost additive effects
are established by exact cart delta. These deductions rely on the declared
single-writer, serial-provider setting. Ambiguous evidence stops further writes.

Known responses and public-reconciled results are durable. Already completed
model calls replay from the local operation record; prepared unsent calls can
resume. Durable-but-unknown writes are never blindly retried.

## Budgets and evidence

DeepSeek Flash is the only model. No local inference is used. A single
serialized model broker prevents races in the shared durable cost ledger.
The pilot has a CNY 0.30 conservative ceiling; the batch and long-lived run
share CNY 2.70, giving an overall ceiling of CNY 3.00. Reservations for unknown
API errors remain charged against the ceiling.

Each run permits at most 20 model requests and 30 candidate API calls.
The model broker stops new requests once 40,000 reported tokens have accrued
for that run. This is a pre-request threshold, not a strict final-token ceiling.
Worker replacement does not reset counters, budget, or model history.

The source and input checkpoint hashes are frozen before execution. Evidence
includes model requests/responses, native API logs, durable state, worker PIDs,
SIGKILL exit status, cutpoint markers, reconciliation reads, native scores,
independent native replay, and public-contract trace checks. AppWorld task
material and execution data are packaged with the project's official encrypted
bundle format rather than published as plain task text.

## Outcomes

Report business completion and native full success separately. Also report
actual fault exposure, replacement count, repeated effects, unresolved results,
incorrect completion claims, model/tool use, cost, recovery delay, and real
elapsed/waiting/active time. No-fault versus interrupted runs share starting
checkpoints and reviewed contracts; one observation per cell gives no
statistical reliability estimate.
