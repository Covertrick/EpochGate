# Independent Real-Agent Recovery Acceptance

This experiment runs the same Pydantic AI Agent with real DeepSeek calls in two
independent arms: official DBOS durability and a NEW experimental EpochGate
multi-turn journal adapter. EpochGate does not instantiate or import DBOS.
The business fixture is synthetic; API responses and process failures are real.
This is integration acceptance, not a task-diversity benchmark.

## Frozen paired protocol

The paired acceptance batch contains one flight-booking task, two conditions
(normal and lost reservation receipt), two independent arms, and two repetitions
per condition per arm: eight fresh task executions. Repetitions are repeated
executions of the same task, not distinct scenarios. Integration/development
runs are excluded from the paired table.

Both arms use the shared `common.py` factory: identical model selection,
temperature 0, 1,024 maximum output tokens per request, user instructions,
five tool names/descriptions/schemas, sequential tools, and usage limits of
12 logical model requests, 16 tool calls, and 24,000 total tokens.
`deepseek-chat` is the default; an explicit `.env` setting may override it.
Provider-side model versions are not pinned. Temperature 0 does not ensure
identical outputs across live calls. No simulated user or fixed tool plan is used.

Both arms get separate fresh copies of the same SQLite receiver and flight list.
The receiver provides stable effect keys, payload equality checks, hard business
constraints, and atomic insert-once effects. Both arms have `get_booking`.
The cheapest valid flight is selected by the model; the scorer independently
derives it from the fixture and reads the actual receiver state.

The failure controller waits for a flushed marker after the reservation
transaction commits, but before the tool returns to the runtime. It then sends
real `SIGKILL`, verifies exit code -9, restarts the same arm without the fault
flag, and verifies completion. This is an unknown-outcome window. Both arms
retry the incomplete operation against the receiver's native idempotency;
the safe replay is a physical request, not a second accepted reservation.

Every completed case receives another process restart. Target call rows and
physical API events must remain unchanged. Normal and crash conditions are
reported separately with identical denominators for the two arms.

## Recovery implementations and limits

DBOS uses `DBOSDurability(parallel_execution_mode="sequential")`, official model
durability, `@DBOS.step()` tool operations, a stable workflow ID, and its own
SQLite system database. Its core recovery implementation is not rewritten.

EpochGate uses the existing `Queue.submit/claim/heartbeat/owns/record/get`
implementation. This experiment ADDS `epochgate_agent.py`: an operation journal
for model inputs/responses and tool outputs, deterministic replay checks, and
Pydantic AI integration. A 3-second native lease is refreshed every 0.5 seconds;
a killed worker is replaced after lease expiry. Stored model responses retain
their logical usage and tool call IDs. Transport timestamps, run IDs, and
conversation IDs are excluded from request hashes; prompt contents, tool
schemas, settings, and model identity are retained. Divergent replay stops.

The adapter checks ownership before dispatch and journal persistence. This is
not an atomic ownership fence at the external business receiver. No concurrent
stale-worker safety claim is supported by this experiment. Unknown tool outcomes
depend on the receiver's idempotency, just as in the DBOS arm. Native EpochGate
`Queue.commit`, file publishing, authorization updates, and world-version
predicates are not exercised here.

The meaningful difference tested is the recovery implementation: official DBOS
step replay versus the added journal using EpochGate native leasing and records.
Both implement the same recovery obligations in this fixture. A tie does not
prove general equivalence, superiority, or novelty.

## Run and evidence

Use Python 3.12 with `dbos==3.7.0`, `pydantic-ai-slim[openai]==2.77.0`,
and `openai==3.62.0`. Configure the workspace `.env` with
`DEEPSEEK_API_KEY`; do not include that file in evidence bundles.

```bash
python -m unittest -v test_journal
python run_paired.py --output /absolute/path/to/new/evidence-directory
```

Raw evidence includes actual model messages, API attempt/response events,
SQLite target/runtime databases, full process logs, SIGKILL marker evidence,
independent state scores, and a pre-run source hash manifest.
Logical usage includes replayed responses; physical API attempts are counted
separately. Reported observed API cost is SDK usage accounting and is not a
verified invoice. No recovery efficiency conclusion should use this tiny batch.
