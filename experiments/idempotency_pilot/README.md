# Independent IdempotencyBench Real-Agent Pilot

This development pilot runs independent Agent + DBOS and Agent + EpochGate arms.
DeepSeek supplies real model responses; tool targets are synthetic benchmark
services. Native IdempotencyBench commit/fault/matcher code is used unchanged
at revision `8d1c19c614f395e76749bdbb5cbb72f3f5175f28`, specifically its
`src/idempotencybench` package, not the separate legacy `paper-artifact` code.

## Protocol

Eight generated tasks (`generate_tasks(1)`), four native fault conditions,
two repetitions, two independent arms give 128 executions. There are eight
templates, not 128 distinct tasks. Conditions are none, timeout before commit,
timeout after commit, and server error after commit. Each native World injects
at most one error, on the first effectful call. The multi-step template's
second effect is not a separately injected fault window.

Both arms receive identical natural-language instructions, tool schemas,
model settings, target mitigation `idem_keys`, public `list_effects`, stable
action keys, and limits: 12 model requests, 16 physical target calls including
runtime recovery queries, and 24,000 logical tokens. Stable keys derive from
task ID, tool, and native-normalized canonical arguments. Key generation is
shared integration plumbing. It changes the original optional-model-key tool
surface, so these results are an adapted runtime comparison, not official
benchmark leaderboard scores. Agents do not receive hidden goal objects.

The DBOS arm uses DBOS 3.7.0 and official Pydantic AI DBOSDurability in
sequential mode. Tools use `DBOS.step`; no custom DBOS recovery loop is added.
Native benchmark errors are returned to the model as error-marked results.
The same prompt directs both models to query before retrying uncertain effects.

The EpochGate arm uses its native Queue leasing/heartbeat and the newly
implemented conversation journal adapter from `agent_integration`.
An additional new tool adapter invokes the existing native EvidencePolicy
on error: UNKNOWN selects QUERY_EFFECT, public read-back confirms exact
action arguments or proves absence, then CONFIRMED selects CONTINUE and ABSENT
selects RETRY with the same key. These choices and observations are journaled.
This measures a configured policy versus model-driven recovery; it does not
isolate the durable runtimes alone. Any gain is not automatically innovation.
Authority/semantic flags remain VALID in these tasks; authorization changes,
version changes, native file publication and atomic target fencing are not tested.

No real SIGKILL is part of this batch. Native World faults occur within a
running worker; persistent JSON snapshots enable investigation/resumption,
but do not demonstrate host-crash atomicity. Native Queue/DBOS journaling is
active, while process-recovery behavior needs a separate acceptance batch.

## Execution

Install `dbos==3.7.0`, `pydantic-ai-slim==2.77.0`, `openai==3.62.0`,
and the pinned benchmark package. Set a local workspace `.env` through
`agent_integration/config.py`; do not include credentials in evidence.

```bash
PYTHONPATH=/path/to/idempotencybench/src python test_adapter.py
PYTHONPATH=/path/to/idempotencybench/src python run_pilot.py --output /tmp/ibench-preflight --preflight --workers 1
PYTHONPATH=/path/to/idempotencybench/src python run_pilot.py --output /tmp/ibench-pilot --workers 4
```

The protocol and source hashes are frozen before model calls. Rerunning the
same controller skips already audited cases, including failures, and validates
the source freeze. It does not silently replace failed cases with successes.
Each worker saves native target state, native scores, actual model messages,
physical API event counters, native runtime databases, and full logs.
The controller independently recomputes native goal/duplicate scores from
target effect rows. Strict completion additionally requires a successful worker
and no duplicate or unrequested effects, with the multi-step goals committed in
the required order. Fault and normal denominators are reported separately.
All eight tasks require completion; no correct-stopping denominator exists.
