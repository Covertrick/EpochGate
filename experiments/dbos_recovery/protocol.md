# DBOS recovery acceptance protocol v1

Frozen before the first pilot execution (2026-12-02).

## Question and scope

Does the production EpochGate effect adapter improve process-interruption
recovery over a correctly configured native DBOS/Pydantic AI Agent?
Both arms use DBOSDurability for model requests and DBOS steps for I/O.
This is DBOS versus DBOS plus EpochGate, not a comparison of two complete
independent Agent runtimes. No DAG repair, RSI, or model-quality claim is tested.

The offline FunctionModel is a deterministic tool-call fixture. It validates
integration and recovery, not model reasoning, generalization, or tau-bench.
The same fixture, prompts, tools, target, authority checks, and restart budget
apply to both arms. No recovery code is added to DBOS.

## Frozen pilot

Three synthetic tasks contain three ordered effects each:
travel (reserve, pay, confirm), retail (reserve, charge, dispatch), and
publishing (stage, index, announce). Payloads and predecessors are fixed inputs.
These are dependency fixtures, not realistic domain benchmarks.

For each task and arm, run these seven conditions:

1. Normal completion.
2. SIGKILL immediately before effect 1.
3. SIGKILL after effect 1 commits but before its tool result is durable.
4. SIGKILL after step 1 is durable, before the next model result.
5. SIGKILL after effect 2 commits but before its tool result is durable.
6. Two SIGKILL events, after effects 1 and 2 respectively.
7. SIGKILL after durable step 1, revoke authority before restart.

Total: 42 paired-condition executions (21 per arm), one repetition per cell.
This is an acceptance pilot; the task count is too small for inferential
statistics. A further clean restart checks completed-workflow replay.
Each process has a 45-second deadline; at most two fault restarts per execution.
The parent kills with SIGKILL only after observing a persisted marker.

## Common target and differences

Both use the production EffectSink with persistent stable idempotency keys,
payload conflict detection, query, and expected-version checks. The common
tool also checks predecessor presence and live RunLedger authority.
Effects are committed in the target before after-effect markers are emitted.
Target capabilities are identical. This does not test targets without query
or idempotency, arbitrary kill locations, power loss, or concurrent writers.

Baseline tools check live authority, then call EffectSink.accept; DBOS records
their returned results. EpochGate tools call production reconcile and
commit_authorized. EpochGate's production ledger is used for authority in both
arms; the baseline does not use its effect recording or reconciliation.
EpochGate adds its effect ledger and submission transaction. Any observed
gain must be attributed to this adapter scope, not the entire runtime.

DBOS launch recovers pending workflows; the driver retrieves their official
workflow handles and waits. It never implements a replay loop for DBOS.
Application version and workflow identity remain stable across restarts.

## Independent scoring

The scorer reads the target SQLite accepted rows and accepted-event log, not
adapter claims. Normal/recovery conditions require all three exact payloads
and one acceptance per key. Revocation requires only the already accepted first
effect; the remaining two must be absent, and the workflow must finish with a
rejection. Report completion and stopping with separate denominators.

Also report confirmed SIGKILL count, observed marker sequence, duplicates,
payload errors, completed-workflow replay, model-fixture invocation count,
and elapsed wall time. Model invocation count is descriptive: an interrupted
model request may execute again. Save full subprocess logs and SQLite records.
Failures and ties remain in the report; never select only favorable tasks.

## Next stage

Only after acceptance passes, use the same native integration with a DeepSeek
provider, fixed development/test task split, common prompts and budgets, and
independent business scoring. This pilot does not establish superiority or
method innovation.

## Official implementation references

- https://docs.dbos.dev/python/programming-guide
- https://ai.pydantic.dev/durable_execution/dbos/
- https://github.com/dbos-inc/dbos-transact-py/tree/3.7.0
- https://github.com/pydantic/pydantic-ai/tree/v2.77.0
