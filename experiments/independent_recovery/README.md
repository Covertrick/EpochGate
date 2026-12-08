# Independent native-runtime recovery

DBOS and EpochGate run in separate subprocesses with different native databases.
The EpochGate worker does not import DBOS; the DBOS worker does not import
epochgate_runtime. Both execute the same frozen managed-write Agent plan against
one identical receiver contract. This is an offline execution-recovery test,
not an online conversational Agent benchmark.

EpochGate uses production `Queue`, `durable_worker.run_one`, and `EvidencePolicy`.
The only Queue adapter forwards target-world observations and adds fault
markers after native durable evidence records. Recovery, lease takeover,
budget restoration and effect queries use the existing runtime implementation.
DBOS uses official workflow/step registration, launch recovery, and existing
workflow retrieval. It has no application-written history/replay loop.

Read [protocol.md](protocol.md) before interpreting the results.
The previous `dbos_recovery` experiment combined DBOS and EpochGate and is only
an adapter acceptance test; it is not the main independent comparison.

## Reproduce

From the repository root, use Python 3.12. For the paired runner install
`dbos==3.7.0`; the full environment used in this session is locked in
`../dbos_recovery/requirements.lock`. EpochGate's native managed-plan worker
requires only the standard library.

```bash
PYTHONDONTWRITEBYTECODE=1 python experiments/independent_recovery/run.py \
  --output /tmp/independent-recovery-new \
  > /tmp/independent-recovery-new.log 2>&1

PYTHONDONTWRITEBYTECODE=1 python experiments/independent_recovery/run.py \
  --output /tmp/independent-recovery-new --audit \
  > /tmp/independent-recovery-new-audit.log 2>&1
```

Use a new output directory; previous evidence is never overwritten.
Add `--smoke` for lost-first-receipt and revoke-after-first checks in both arms.
Each worker process has a 45-second deadline, including the native recovery
wait. SIGKILL is sent only after the persisted marker is observed.
The full matrix has 42 cases and 42 expected SIGKILL events, plus a clean
restart check after each completed/stopped case.

For a stronger dependency-isolation check, use a Python interpreter where
`importlib.util.find_spec("dbos")` is `None`:

```bash
PYTHONDONTWRITEBYTECODE=1 /path/to/plain/python3.12 \
  experiments/independent_recovery/verify_no_dbos.py \
  --output /tmp/epochgate-without-dbos-new
```

This executes four EpochGate conditions, including two consecutive SIGKILL
events, real lease takeover, and authority revocation. It does not use the DBOS
runner or library in the worker.

Generate the audited report and complete evidence archive:

```bash
PYTHONDONTWRITEBYTECODE=1 python experiments/independent_recovery/report.py \
  --evidence /tmp/independent-recovery-new \
  --isolation /tmp/epochgate-without-dbos-new \
  --report ../Independent_Recovery_Report.md \
  --archive ../Independent_Recovery_Evidence.zip
```

Scoring checks receiver effects, exact payload/receipt hashes, world state and
acceptance events. The audit also checks matrix completeness, frozen source
hashes, native terminal records, takeover epochs, DBOS recovery logs, runtime
database separation, and clean-restart evidence.
