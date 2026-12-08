# EpochGate: Contract Feedback and Bounded Repair

Started: 7 December 2026. Status: completed and verified.

The user explicitly authorized implementation, real-agent testing, diagnosis,
and further iterations. This reopens the relevant implementation work after
the 4 December route freeze. Earlier evidence and source archives remain intact.

## Question and acceptance criteria

Can schema-faithful normalization, actionable refusal feedback, and continued
execution after rejected completion improve native task completion without
weakening purchase authorization?

The first revision changes three things:

1. Canonical five-digit numeric ZIP strings are converted to the integer encoding
   required by the pinned AppWorld API. Different addresses and noncanonical
   values remain rejected.
2. A rejected checkout returns the exact current-versus-authorized cart
   differences. Address refusals identify mismatching fields. These are public
   contract facts; no hidden evaluator output is exposed to the agent.
3. A rejected `done=true` returns unfinished-work feedback and continues within
   the existing budget, instead of ending the loop.

The model still proposes every business action. Feedback does not automatically
execute a correction or grant new authority.

## Initial protocol

- Use native AppWorld, the same `deepseek-flash` API and obligation-binding policy.
- First reproduce slots 37 and 92 with the archived runner and the revised runner
  from identical saved checkpoints.
- Retain all attempts. Do not replace failures or relabel development examples as
  held-out evaluation.
- Diagnose failures before changing code. Freeze each distinct runner revision.
- After diagnosis, run all eight previously exposed development tasks, including
  slot 181, which lacked a complete final comparison in the earlier batch.
- If stable, repeat the unchanged final revision to assess repeatability.
- A new-task evaluation, if feasible within budget, must be declared before its
  model runs and scored separately.
- Preserve the native evaluator, reviewed purchase/restoration stages, tool
  availability, 20 candidate-call limit, 20-turn limit and conservative
  25,000-token limit unless a later revision explicitly records a change.
- Record native complete-task success separately from reviewed business progress,
  refusal counts, actual model usage and cost.
- Reserve at most CNY 3 for this session using a single durable API budget ledger.
  This is a tariff-based conservative ceiling, not a provider billing assertion.
- No local model training or inference. Local code only operates the simulator,
  deterministic checks and analysis.

## Scope of conclusions

These are exposed development continuations, not a long-duration recovery
benchmark. No new worker crash is injected by this initial protocol. Improving
this harness does not establish a novel recovery algorithm, superiority over
another framework, or hours-long reliability. The intended immediate deliverable
is an auditable engineering improvement with preserved checks and measured
before/after task outcomes.

The measured outcomes are recorded in
[the results report](EpochGate_Feedback_Results_20261207.md) and its JSON ledger.
The three implementation iterations, full paired repeats and frozen transfer
check are complete. All intermediate failures are retained.

## Frozen transfer check

Before transfer model calls, four previously unused instances were selected:
`4815c06_2`, `b6d1f70_2`, `b6d1f70_3`, and `4242c97_1`. They cover purchase plus
cart restoration, two-recipient delivery with gift wrapping, and ranked
color/size selection. These are new instances of familiar task templates.

Inputs are original native tasks with reviewed bindings obtained through public
APIs. Both revisions receive identical bindings and initial-state checkpoints.
There is no supplied execution plan beyond the same reviewed target-stage
representation used in development. Every business write remains model-selected.
No hidden evaluator is loaded during preparation.

Run the archived original and frozen R3 once each on all four instances:
4 tasks × 2 versions = 8 additional real-agent executions. Keep failed cases;
do not modify R3 using transfer outcomes and still call the same cases held out.
The transfer check begins from initial native state, so it measures execution
with reviewed constraints, not post-crash recovery or the full unassisted
AppWorld benchmark.

R3 SHA-256:
`4c57001f232b4132aeeada640e73a75b94514e10ae74eff8f88e3a17dc9a7940`.
The input freeze and checkpoint digests are retained in the encrypted artifact.
