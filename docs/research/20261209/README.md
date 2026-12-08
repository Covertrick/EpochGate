# Recovery engineering snapshot — 9 December 2026

This branch preserves the latest validated engineering implementation through
7 December, its earlier experiment adapters, and selected aggregate reports.
It builds on upstream `main` at `88427b3`, including the already merged E4
fair-repair work. It is a research snapshot, not a new release or a claim that
EpochGate outperforms other recovery systems.

## What to use

| Component | Code | Evidence and scope |
| --- | --- | --- |
| Durable task obligations | [`obligations.py`](../../../packages/runtime/src/epochgate_runtime/obligations.py), [`obligation_adapter.py`](../../../packages/runtime/src/epochgate_runtime/obligation_adapter.py) | Remaining quantities, confirmed effects, unknown requests, phase transitions and persisted ownership. Uses reviewed effect contracts. |
| Goal proposals and resource binding | [`obligation_proposals.py`](../../../packages/runtime/src/epochgate_runtime/obligation_proposals.py), [`goal_bindings.py`](../../../packages/runtime/src/epochgate_runtime/goal_bindings.py) | Goal retention and public resource matching; proposed goals remain unreviewed. Fully automatic trustworthy contracts are unvalidated. |
| Current refusal/repair harness | [`obligation_pilot`](../../../experiments/obligation_pilot/README.md) | R3 engineering comparison: native success 16/16 versus 10/16 on eight tasks repeated twice; 4/4 versus 2/4 on four new familiar-template instances. Inputs are host reviewed. |
| Worker replacement and ambiguous outcomes | [`recovery_state.py`](../../../experiments/obligation_pilot/recovery_state.py), [`recovery_process.py`](../../../experiments/obligation_pilot/recovery_process.py) | Local process-kill qualification and expired-lease takeover; native provider survives. |
| Native multi-tool qualification | [`complex_recovery`](../../../experiments/complex_recovery/README.md) | Retained incomplete attempts; zero fully qualified complex recovery executions. |
| Earlier comparisons | `experiments/agent_integration`, `evidence_recovery`, `evidence_formal`, `undobench_study` | Historical independent arms and audit code; corresponding evidence does not establish superiority over DBOS or Call4Agents. |

Use the current obligation harness for further engineering work. Earlier
`dynamic_recovery*`, `hard_recovery*`, `authority_diagnostic`,
`dbos_recovery`, `independent_recovery` and `idempotency_pilot` directories
remain because later adapters import them by explicit path and because they
document the historical experiment revisions. Some early workers bypassed
business-condition checking; the later evidence adapters supersede that path.
Historical sources are preserved rather than retroactively changed.

## Read the results

- [Implementation validation](EpochGate_Recovery_Implementation_Validation.md)
  and [formal comparison](EpochGate_Evidence_Formal_Results.md): no demonstrated
  recovery completion advantage; factory-task scoring had a contract defect.
- [UndoBench study](EpochGate_UndoBench_Results.md): adapter comparison and
  benchmark audit; not a superior-method result.
- [Obligation design](EpochGate_Obligation_Binding_Plan_20261204.md),
  [intake repair](EpochGate_Obligation_Intake_Fix_20261204.md), and
  [original three-policy pilot](EpochGate_Obligation_Live_Results_20261204.md):
  reviewed business completion tied at 5/7.
- [R3 refusal/repair comparison](EpochGate_Feedback_Results_20261207.md):
  measured engineering gains under shared reviewed inputs and budgets.
  Changes bundle normalization, context handling and actionable feedback;
  this is not an isolated algorithm ablation.
- [Original interruption cohort](EpochGate_Long_Recovery_Results_20261207.md)
  and [targeted follow-up](EpochGate_Long_Recovery_Followup_Results_20261207.md):
  two follow-up cases complete with 3/3 and 5/5 actual kills. The two-hour case
  spent about 1.997 hours waiting and only 14.5 seconds outside waits.
  This validates specific local replacement behavior, not two hours of reasoning.
- [Native multi-tool results](EpochGate_Complex_Recovery_Results_20261207.md):
  zero fully qualified executions; missing cutpoints and budget stops retained.
- [Research-route freeze](EpochGate_Route_Freeze_20261204.md): the earlier
  paper routes lacked established contributions. Subsequent engineering tests
  do not reverse that publication assessment.

## Offline verification

Python 3.12 is required. From the repository root:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -e packages/runtime \
  -r experiments/recovery_snapshot/requirements.txt
.venv/bin/python experiments/recovery_snapshot/verify.py
```

This command checks source/report hashes and runs synthetic, offline mechanism
tests in separate processes. It does not launch paid agents or native benchmark
experiments. The original 36 obligation qualification cases have been restored
unchanged as `packages/runtime/tests/test_obligations.py` from the archived
implementation artifact. Provenance is recorded in
[`source_manifest.json`](source_manifest.json).

See [verification](verification.md) for the actual checks run for this commit.
Passing software checks are not additional benchmark executions.

## Reproducing historical live runs

Raw traces, native databases, checkpoint files, protected AppWorld task data,
host-reviewed per-task choices and credentials are absent from this public
branch. It therefore supports standalone mechanism verification, but is **not
a complete end-to-end live benchmark package**. Historical encrypted evidence
artifacts remain in the user's workspace.

AppWorld experiments used source commit
`42b5bcf3cd334fee33f0c37c02070a9f5807add5` and public recovery corpus
`05fff6cf5d828bd6ebb5f8a6586bbdf4b756f5cf`. Follow each retained protocol and
the corresponding evidence artifact's setup instructions. STT-Arena and
UndoBench adapters require their original external source/data checkouts.
Many historical entry points retain the original `/tmp/epochgate-*` defaults;
they are archival paths, not downloaded dependencies. Some runners expose
path overrides; others require the original directory layout.

Reports here are byte-for-byte copies of the workspace aggregates. Their
relative links to absent JSON/ZIP files and historical absolute paths refer to
the retained local evidence, not files promised in this branch. The selected
CSV tables contain aggregate metrics only. A later real-model experiment needs
its own frozen question, inputs, baselines and spending authorization.
