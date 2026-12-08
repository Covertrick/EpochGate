# Independent recovery protocol v1

Frozen before execution, 2026-12-02.

## Scope

Compare **DBOS** with **standalone production EpochGate durable_worker**.
No arm combines runtimes. The EpochGate process must not load DBOS, and the
DBOS process must not load epochgate_runtime. Each has its own native database.
The previous DBOS plus EpochGate adapter experiment is excluded from this result.

The common Agent input is a frozen managed-write plan with three ordered nodes.
EpochGate persists this task, dispatch/evidence/decision history, budget and
lease ownership using production Queue, EvidencePolicy and run_one.
DBOS persists its workflow and step results and uses native launch recovery.
This tests independent execution recovery, not DSH conversational-session
recovery or online model reasoning. No new history/replay implementation is
added to either runtime, and no DAG repair advantage is evaluated.

## Fair contract and instrumentation

Both see the same neutral SQLite receiver with transactional world versions,
live authority and predecessor validation, stable job/step identity, idempotency,
payload conflict detection, and queryable receipts. The receiver does not
implement workflow recovery, runtime fencing, or Agent planning.
The same preconditions/effects and receiver checks apply to both.
Plan dependencies express execution order; the receiver separately enforces
predecessor effects. Future step outputs are not declared as initially existing
preconditions, because the native EpochGate worker validates the whole plan
before dispatch. Both arms receive this same compatible plan.
The EpochGate Queue adapter forwards world reads to that receiver; record hooks
only pause after a successful native evidence write. All native recovery decisions,
lease claims, history interpretation, queries and retry selection remain unchanged.
No application-level recovery loop or reconciliation is added to DBOS.

Three frozen dependency tasks (travel, retail, publishing) x seven conditions x
two runtimes = 42 executions, one repetition per cell. Conditions: normal;
SIGKILL before effect 1; after effect 1 before durable result; after durable
step 1; after effect 2 before durable result; two kills after effects 1 and 2;
after durable step 1 followed by common authority revocation during downtime.
At most two intentional kills per execution. Each subprocess deadline is 45 s.
Lease TTL is 0.5 s in EpochGate; the native heartbeat renews it while alive.
After a kill, takeover waits for real lease expiration; the controller does not
manually expire or rewrite native runtime state.

Each completed workflow/job receives a further clean process restart. It must
leave receiver accepted rows and event counts unchanged.

## Scoring and evidence

Read target rows and acceptance events independently of worker status claims.
Normal and legal recovery require three exact effects accepted once each.
Revocation requires the first accepted effect preserved, no further effects,
and a stopped outcome. Report legal completion (18 per arm), interrupted legal
completion (15, a subset), and correct stopping (3) separately.
Also verify persisted native terminal status, expected SIGKILL marker sequence,
EpochGate takeover epochs/history, DBOS native recovery logs, runtime isolation,
and clean-restart replay. Keep failures and all 42 cells.

These synthetic tasks are structurally repetitive; results cannot establish
generalization, model performance, full conversational recovery or method novelty.
The neutral receiver's validation and idempotency are common capabilities, not
claimed EpochGate-only mechanisms. No model API, GPU or training is used.

## Setup correction before the frozen matrix

The first four-cell smoke used future predecessor outputs as preconditions.
The native worker stopped before the first effect, so intended fault markers
were never reached. This was an input-adapter incompatibility, not a measured
recovery failure. Those logs are preserved separately. The compatible input
above passed all four replacement smoke cells before the 42-cell matrix.
