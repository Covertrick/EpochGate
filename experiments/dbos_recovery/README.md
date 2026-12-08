# Native DBOS recovery acceptance pilot

This experiment compares native DBOS/Pydantic AI with and without the production
EpochGate effect adapter. The same DBOSDurability Agent, durable I/O steps,
target service, stable keys, live authority checks, and tasks run in both arms.
DBOS automatically recovers pending workflows on launch.

Read [protocol.md](protocol.md) for the frozen scope, faults, denominators, and
limitations. This is an offline integration acceptance test, not an LLM benchmark.
The three task labels are ordered synthetic dependency fixtures.

## Reproduce

Use Python 3.12 in an isolated environment. No GPU or model API is used.
From the repository root:

```bash
python3.12 -m venv /tmp/epochgate-dbos-venv
/tmp/epochgate-dbos-venv/bin/python -m pip install \
  -r experiments/dbos_recovery/requirements.lock

PYTHONDONTWRITEBYTECODE=1 /tmp/epochgate-dbos-venv/bin/python -m pytest \
  -c /dev/null -q -o cache_dir=/tmp/epochgate-dbos-pytest-cache \
  experiments/dbos_recovery/test_scoring.py \
  experiments/dbos_recovery/test_provider.py

PYTHONDONTWRITEBYTECODE=1 /tmp/epochgate-dbos-venv/bin/python \
  experiments/dbos_recovery/pilot.py \
  --output /tmp/epochgate-dbos-pilot-new \
  > /tmp/epochgate-dbos-pilot-new.log 2>&1

PYTHONDONTWRITEBYTECODE=1 /tmp/epochgate-dbos-venv/bin/python \
  experiments/dbos_recovery/audit.py \
  --output /tmp/epochgate-dbos-pilot-new \
  > /tmp/epochgate-dbos-pilot-new-audit.log 2>&1

PYTHONDONTWRITEBYTECODE=1 /tmp/epochgate-dbos-venv/bin/python \
  experiments/dbos_recovery/report.py \
  --evidence /tmp/epochgate-dbos-pilot-new \
  --report ../DBOS_Recovery_Pilot_Report.md
```

Choose a new output directory; the runner refuses to overwrite previous evidence.
Add `--smoke` for one post-effect SIGKILL case per arm.
Raw logs, SQLite databases, markers, results, and `cases.jsonl` are stored in the
chosen output directory. `summary.json` contains separate completion, stopping,
and interrupted-completion denominators.

The runner makes no DBOS recovery decisions: it registers the same workflow,
launches DBOS, and retrieves the existing workflow handle after a crash.
Completed-workflow replay must leave both target events and model calls unchanged.

## Implementation boundary

- `worker.py`: native Agent integration, shared target adapter, fault markers.
- `pilot.py`: subprocess SIGKILL controller and independent target scorer.
- `test_scoring.py`: negative controls for missing/wrong/extra/duplicate effects.
- `audit.py`: raw SQLite rescoring, matrix completeness, native recovery log checks.
- `report.py`: English report generated only after the raw-evidence audit passes.
- `deepseek_model.py`: next-stage provider construction and common usage budget;
  constructor tested offline, API requests not tested.
- `requirements.lock`: exact installed environment.

EpochGate calls production `reconcile` and `RunLedger.commit_authorized` from
`packages/runtime/src/epochgate_runtime`. It does not use the experimental
Claim simulator or the previous E4 strategy fixture.
The baseline reads RunLedger only as the shared authority source and relies on
the receiver's idempotency for interrupted-step replay.

The target's own idempotency is responsible for deduplicating repeated baseline
submissions. Native DBOS does not make arbitrary external I/O exactly once.
SQLite DBOS storage is the official development/test option; these results
do not certify a PostgreSQL production deployment.

## Next stage

The online DeepSeek model and complex business task evaluation have not run.
Their specification must freeze input tasks, development/test split, common
provider configuration, identical prompts and budgets, and independent scoring.
No conclusions about EpochGate superiority or method novelty follow from this
acceptance pilot.
