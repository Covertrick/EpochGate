# Online business recovery stage: implementation requirements

Status: not executed. The FunctionModel pilot is not this stage.

## Keep the comparison interpretable

Use the same Agent, DeepSeek provider, task prompt, tool schema, receiver
capabilities, live business checks, retry budget, and fault schedule.
Retain the complete native DBOS durability implementation in the baseline.
Do not remove receiver idempotency to manufacture duplicates.

Before spending on model evaluations, identify a concrete difference in the
two arms' recovery decisions under the same observable state and budget.
The current receipt-query versus idempotent-resubmission difference may reduce
submission attempts, but does not by itself improve task completion.
If the correctly configured arms make equivalent decisions for the proposed
faults, stop the superiority experiment rather than expand repetitive tasks.
Do not use missing baseline validation or incomplete baseline continuation
as the claimed mechanism difference.

The current adapter comparison is DBOS versus DBOS plus EpochGate.
A future standalone EpochGate versus DBOS comparison additionally requires
EpochGate's Agent conversation/checkpoint recovery path. The current effect
adapter alone cannot support that broader claim.

## Small task pool before a formal evaluation

Implement eight tasks with genuinely different business constraints, then select
development and held-out cases before model runs:

| Task | Observable state | Required business decisions |
|---|---|---|
| Replace a retail order | Stock, approved substitutes, price ceiling, original order | Choose a permitted replacement, release the old reservation, charge only the difference |
| Partial refund | Line items, delivery status, refund ceiling, prior credits | Refund only eligible quantities and prevent refunding an already credited line |
| Split fulfillment | Stock by warehouse, shipping budget, reservations | Allocate quantities across warehouses without overselling or exceeding shipping budget |
| Rebook travel | Existing bookings, alternatives, cancellation fees, budget | Reserve a compatible alternative, cancel the original at the right point, stay within budget |
| Transfer a project allocation | Source balance, destination ceiling, transfer receipt | Preserve total allocation and do not repeat a transfer after a lost reply |
| Publish a revised release | Approved revision, artifact digest, current announcement | Publish the approved revision and announce only its actual committed digest |
| Escalate a support case | Role, escalation permission, queue capacity, prior assignment | Assign only under live permission and avoid leaving two active assignments |
| Cancel an incomplete bundle | Completed component effects and cancellation rules | Compensate applicable components once and preserve non-refundable components |

These are specifications, not completed fixtures or official benchmark tasks.
Implement an independent final-state and process-effect scorer for each.
Give the Agent state-query tools rather than any tool that returns the correct
action or a precomputed solution. Use identical tool validation in both arms.

## Faults and scoring

First run normal executions to check model/tool integration. Then replay the
same initial states with parent-injected SIGKILL before an effect, after an
effect but before a durable result, and after partial durable completion.
Inject the same external state update into both arms while the process is down.
Capture an acknowledged controller marker for the exact effect boundary.

Report model/task errors separately from recovery errors. Score legal completion,
required stopping, compensation correctness, duplicate effects, unauthorized
effects, and added recovery latency with the same denominators in both arms.
Never discard a task because EpochGate does not win.

Prerun budget: eight tasks x two arms x three conditions x two repetitions = 96
executions, including user simulation only if the task requires it. Estimate
token use and cost from a small provider integration check before starting this
entire matrix. The current factory sets 12 model requests, 16 tool calls, and
24,000 total tokens per Agent execution; these limits are not yet an enforced
cross-restart billing cap. Record physical API calls across process restarts
and enforce that cap in the final online runner.

The API credential is not currently configured in the execution environment.
Use `DEEPSEEK_API_KEY`; do not put credentials into the repository or report.
