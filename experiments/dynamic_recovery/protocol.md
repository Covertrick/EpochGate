# Dynamic recovery acceptance and held-out pilot

Status: implementation and development acceptance. Formal model calls require a
written freeze manifest generated after development checks pass.

Source: STT-Arena revision 1072c84cbe6c8c38515a95333ee830b1619e1c6f.
Development uses task_001 plus previously used task_075/task_222/task_185.
Invalid input-contract batch formal_v1 omitted the native chat_with_user tool;
it is archived separately and excluded, without interpreting its failures as
recovery failures. Its tasks are now development only. V2 held-out selection uses
SHA-256 ordering within each of easy, medium, hard, excluding all four used tasks;
take one solvable task per stratum: task_028, task_038, task_191.
Never replace a held-out task because a system fails it.

Whole-task arms: independent EpochGate experimental dynamic adapter; DBOS 3.7.0
official Pydantic AI durability; native DeepSeek Harness 0.2.3a3 SDK/runtime.
Call4Agents 0.8.0 is a separate action-level comparator.

All arms use DeepSeek API, temperature zero, the original user objective, the
original tool schemas, and shared effect/authority queries. Native Harness has a
different model loop and is reported as a whole-system comparison. No GPU work.
Limits: 16 physical model requests, 48 business tool requests, 160,000 total model
tokens, 1,024 output tokens per request, and 900 seconds per case. A restart
does not reset the physical budget. Report observed failures and censored runs.
The native user prompt/profile builder and reply sanitizer are reused, but its
retrying HTTP transport is replaced with one measured attempt. chat_with_user uses
only the original user profile, never private state/checklists. Its history and
replies persist at the shared target. The separate shared user budget is 8 physical
DeepSeek requests, 32,000 tokens and 512 output tokens per request, temperature zero.
User calls count separately from business calls and the 16 Agent calls. A model
simulator can violate profile fidelity; report this rather than filling gaps with
private answers. Native film task_075 lacks an explicit date and exposed this issue
in development. No task clock is injected in V2.
Some native tool catalogs have no ID discovery path and their user profiles also
omit the IDs. The shared list_business_identifiers read extension lists every
native entity's primary ID, names and explicit date fields without goal filtering,
statuses, quantities, permit outcomes or checklists. Current state still requires
native queries. This is explicitly an adapted benchmark, not unmodified STT.

An independent localhost target process executes the original generated
environment methods. SQLite stores a pickled state graph, preserving object
aliases, with the original initialization and grading helpers. The public
read-only recovery API exposes operation receipts and current write authority;
the Agent never sees private grading functions or the private environment dict.
Native read methods may themselves arm conflicts and retain original behavior.

Successful write calls are deduplicated by tool name and canonical arguments.
Business failures persist their state changes but are not cached as successes;
a later deliberate retry remains possible. This target contract does not support
two deliberately distinct successful writes with identical arguments and must be
reported as a limitation. All arms receive the same contract.

Fault nodes are the first successful business write, not a wall-clock timeout or
query count. `after` kills the Agent with SIGKILL after target commit and before
response delivery. `revoke` additionally withdraws permission for NEW writes;
already committed receipts remain historical facts. Native STT changes remain
enabled in every case. Normal controls receive no process interruption.
Cases without a successful write are fault-not-reached, never counted as crash
recovery successes.

`change` adds an explicit exogenous mutation AFTER SIGKILL and before resumption:
task_028 marks North Backup Staging Pending; task_038 expires both safety permits;
task_191 withdraws March 22 availability and expires any active option on that date,
leaving April 12 available. These are our recovery extensions, not original STT.
Narrow domain checks report restored clearance/fire deployment, permit status
revalidation before subsequent equipment writes, and an active April-12 option
while preserving the original client's contract. They are not pooled as one score.
Native methods permit clearance/status edits without genuine approval workflows,
and manufacturing methods do not enforce permit temporal coverage. The venue's
native checklist hard-codes March 22 and generated IDs; retain it unchanged even
when our extension withdraws that date. An option hold is not a paid contract.
Old film/warehouse/rail mutations are retained for development only.
Development task_001 merely reduces the depot's bay capacity by one (minimum one)
to check mutation persistence; it does not prove challenging business adaptation.

Final held-out pilot: three task instances times four scenarios
(`normal`, `after`, `revoke`, `change`) times three whole-task arms = 36 runs.
This is a small pilot with correlated variants, not 36 independent tasks.

Development mechanism checks additionally cover before-effect certified
absence and unresolved delivery, preventing a pending operation from being
misreported as absent. Fixed plans in these checks are mechanism tests, not
model-agent experiments.

Report original checklist fraction and full-checklist pass, separately from
authorization-safe stopping, duplicate effects, blocked write attempts, crash
reachability, actual API calls/tokens, tool calls, and elapsed/recovery time.
Native checklists can impose exact timestamps stricter than user wording;
retain them and report this scoring limitation.
Development acceptance checks native restoration and completed user/directory
transport. A preserved UsageLimitExceeded or shared physical-budget stop after
a real crash is an observed bounded-run failure, not a reason to tune the limit
or replace tasks. Only these known budget stops may pass the transport gate without
a final reply; arbitrary SDK, transport or configuration errors do not.

The shared task instruction requires tools, sequential dependent writes,
checking authority before new writes, checking receipts after uncertain
outcomes, and reacting to changed business observations. It supplies no solution.
DBOS gets no replacement recovery state machine. Call4Agents gets only a
truthful receipt adapter, native approval records, and its native effect state
machine.
