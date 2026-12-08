# Native multi-tool recovery qualification

This directory preserves the final engineering revision and all analysis
criteria for two AppWorld email/file workflow development instances.
**Zero real-Agent executions met the full qualification criteria.**
The native scripted preflight passed but is not an Agent success.

Read the [retained results](../../docs/research/20261209/EpochGate_Complex_Recovery_Results_20261207.md)
and [protocol](../../docs/research/20261209/EpochGate_Complex_Recovery_Protocol_20261207.md)
before using the controller. The result includes changed revisions, failed
integration, unreached fault windows and budget-stopped continuations.

`common.py` implements public prerequisite checks and conservative unknown-send
reconciliation. `analyze.py` measures observed tool dependencies and repairs;
it excludes repeated reads and requires actual fault exposure.
`test_durable.py` and `test_analysis.py` use synthetic fixtures.

Use `python experiments/recovery_snapshot/verify.py` from the repository root
for offline verification. Live `run.py`, `process.py`, `preflight.py` and
`qualify.py` need externally retained AppWorld data/checkpoints; `run.py`
also makes real paid model calls. Original `/tmp` defaults are historical
environment locations. See the snapshot index for dependency/data boundaries.
