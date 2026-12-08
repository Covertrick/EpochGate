# Obligation and refusal/repair pilot

Current engineering source: `live.py` includes the R3 repairable-feedback
harness; `recovery_state.py` and `recovery_process.py` add durable continuation
state, receipt reconciliation and worker replacement. These sources are the
7 December validated revision, not the original three-policy pilot runner.

The [snapshot index](../../docs/research/20261209/README.md) distinguishes the
original tied three-policy result, subsequent engineering improvements, local
process recovery and the failed multi-tool qualification.

For offline mechanism verification, use:

```bash
python experiments/recovery_snapshot/verify.py
```

Run that command from the repository root after installing its requirements
and the runtime package. Tests use synthetic public fixtures and scripted model
stubs; they do not call DeepSeek or require AppWorld.

Live entry points require the pinned native AppWorld installation, externally
retained protected inputs and reviewed bindings. `live.py --help` documents
input path overrides. `feedback_experiment.py` retains the original archived
runner comparison. `recovery_experiment.py` retains historical checkpoint
locations and includes real SIGKILL and optional two-hour waiting conditions.
These controllers make paid model calls when invoked; they are not offline
tests. No live runner is launched by the snapshot verifier.
