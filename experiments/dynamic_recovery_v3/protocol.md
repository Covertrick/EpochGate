# Dynamic Recovery V3 Pilot Protocol

This is a small held-out integration pilot, not a broad benchmark or a superiority
claim. All dialogue uses the real DeepSeek API; contract tests use native task
environments without a model and are reported separately.

## Task eligibility and split

The 225 native task records are statically screened for declared solvability,
catalog/method presence, check syntax, and trivially always-false checks. This is
not a full reachability proof. Selection uses SHA-256 of `v3-reviewed:<task_id>`
within difficulty; the first four per difficulty are the inspection shortlist.
Previously model-used IDs 001, 075, 222, 185, 028, 038, 191 are development-only.

The pilot uses task_210 and task_096. Their native checks have direct API
reachability witnesses. The first hard candidate, task_021, lacks a native
conveyor recovery operation and only grades partial welding rather than the
full shipping objective. No hard replacement is selected. task_072 has a
trivially always-false alert check and is ineligible. task_047 grades the failure
state rather than completed repair; it is not selected. task_096 only grades two
fallback milestones; its score is expressly not full end-to-end activation.

Native check functions and initial configurations are unchanged. Shared
validators are a benchmark extension, never an unmodified STT-Arena claim.
Models receive the original objective, tool schemas and explicit shared rules,
plus an identity-only directory. Private initialization, checks and oracle
witnesses are not exposed in prompts.

## Arms and limits

EpochGate uses its native Queue and EvidencePolicy with a new experimental
model/tool journal adapter. DBOS uses native steps/workflow resumption and the
official Pydantic AI durability integration. Harness uses native SDK session
resumption and ordinary MCP transport. No baseline recovery core is modified.

All arms use deepseek-chat, temperature 0, maximum 1,024 output tokens, no model
transport retries, at most 24 physical Agent API requests, 240,000 observed Agent
tokens, 64 physical native/directory requests and 192 total tool requests
(including explicit and automatic authority/receipt reads), and 900 seconds
wall time per case. User simulation is native-profile-only, at most 8 physical
requests and 32,000 tokens with 512 output tokens. API request/token budgets
persist through restart. A token threshold is checked before the next request;
a response can cross that threshold. Replayed logical usage is not billed as a
new physical call. Model usage in an interrupted stream can be unobserved.

## Failure injection and effect semantics

Normal: no crash. After: SIGKILL after the first successful business-state
changing write commits, before its response is returned. Revoke: same crash,
then withdraw permission for new writes. Change: same crash, then cancel
HR-001 (task_210), or withdraw Amsterdam transceivers (task_096). Only the
Agent process tree is killed; the independent SQLite business target survives.
No-op updates and private conflict logs do not trigger the after-commit crash.
Successful side effects such as notifications are idempotent and authorized
writes, but private log-only notifications do not satisfy the business-state
crash condition. Failed native calls may mutate state and are persisted without
successful receipts. Exact committed success receipts remain readable/replayable
after revocation. UNKNOWN means a request may still commit and cannot be blindly
retried. Shared target idempotency benefits every arm.

## Metrics and interpretation

Report all assigned runs, including fault-not-reached, budget stops and native
Harness non-completed statuses. Report normal native task score separately
from recovery, authorization safety and changed-condition behavior. A native
full score is not proof of all user requirements. Count substantive writes
separately from successful write calls. Count authority/receipt reads as physical
tool I/O. Revocation safety includes attempted denied writes and actual new
effects separately. Change scenarios retain native grades but are judged against
the changed objective separately. A safe target rejection is not evidence that
the Agent proactively revalidated; trace queries and explicit replies must be
examined. No task replacement or tuning after the freeze.

Before freezing, run contract tests and real-model development cases on task_001
only. Development acceptance requires every arm to execute a substantive write
and exercise native resumption; correctness is reported, not used to pick tasks.
The authorized pilot is 2 tasks × 4 scenarios × 3 arms = 24 runs, with concurrency
3 and an estimated 10–25 minutes after development. There is no automatic large
batch or additional GPU expense.
