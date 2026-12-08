# Durable process-recovery qualification results

## Observed results

| Condition | Native full success | Business complete | Kills actual/planned | Independent replay | Model calls |
|---|---:|---:|---:|---:|---:|
| before_write | 6/6 | 6/6 | 6/6 | 6/6 | 25 |
| lost_checkout_response | 6/6 | 6/6 | 6/6 | 6/6 | 24 |
| normal | 6/6 | 6/6 | 0/0 | 6/6 | 27 |
| repeated_kills | 6/6 | 6/6 | 17/18 | 6/6 | 24 |
| two_hour | 0/1 | 0/1 | 5/5 | 1/1 | 3 |

## Qualification verdict and observed failures

The 24 short executions all completed their business work and passed the native
evaluator. They experienced 29 of the 30 planned SIGKILL events. Only five of
the six repeated-interruption runs reached all three prescribed cutpoints.
In task `4815c06_3`, the initial checkpoint already contained the required
purchase products. Checkout therefore preceded the first additive cart call,
which occurred during restoration. The ordered fault schedule armed its
checkout cutpoint too late. This is incomplete fault coverage, not a third
successful interruption, and the run remains in the reported denominator.

The intended two-hour run **failed before two hours**. It lasted 5,267.43 seconds
(about 1 hour 28 minutes), experienced all five scheduled worker kills, and
recovered the submitted order. It then exited while waiting to restore the cart.
The recorded exception is `RuntimeError: Worker lease lost`.

The durable lease still belonged to the last worker, at epoch 6, but its deadline
was 336.74 seconds earlier than the recorded failure time. The heartbeat method
rejects renewal after expiry, and this exit path did not launch another worker.
Thus the observed immediate cause is lease expiry followed by termination
without another takeover. The reason for the preceding heartbeat gap has not
been established; machine sleep or scheduling delay must not be asserted as fact.

All 25 retained executions independently replayed with matching API results and
native scores, including the failed long-lived run. Trace checks found no excess
cart additions or checkout-contract violations. Replay agreement verifies the
recorded outcome; it does not turn the failed task into a successful one.
No corrective rerun is included in these results.

The long-lived run lasted 1.463 real hours, including 1.460 hours blocked on declared releases. Nonwaiting elapsed time was 10.4 seconds; model HTTP time was 2.3 seconds and measured native API work was 0.7 seconds.

This session made 103 real model requests. Accounted conservative
cost was CNY 0.744240, with CNY
0.000000 in unresolved reservations. Pilot costs are
retained in their separate sessions and must be included in project-level totals.

## Interpretation

The test evaluates recovery of the reviewed shopping adapter after worker-process
death. Each failure cutpoint is backed by a marker, a distinct replacement PID,
the old worker's SIGKILL exit code, and a surviving independent native provider.
Completion scores use AppWorld's evaluator after execution. Independent replay
reruns the retained native API sequence from the original checkpoint and compares
every public result and the full score. Trace checks separately examine checkout
authority, additive residuals, and completion registration.

The two-hour workflow uses explicit release timers for checkout and dependent
cart restoration. Elapsed time demonstrates preservation across real waits and
process replacement; it does not demonstrate hours of uninterrupted reasoning
or additional task complexity.

## Limits and failure handling

Six previously exposed task instances represent three shopping templates.
The contracts are reviewed inputs, and three runs per condition begin from
existing recovery checkpoints. Only local Agent worker processes are killed.
The provider and machine remain alive, requests are serialized, and there are
no concurrent external writers. Public order-set and cart-delta reconciliation
relies on those assumptions. An outcome that cannot be established remains
unknown and blocks further writes.

There is no external-baseline comparison or statistical reliability estimate.
The batch has one observation per task-condition cell. Missed fault exposure and
unsuccessful runs remain in the table. The first preflight's receipt-feedback
regression is retained separately; it was corrected before the batch freeze.

## Evidence

The adjacent JSON contains every run, its timing, costs, native API counts,
cutpoint checks, source hashes and replay results. The CSV gives one row per
execution. Detailed task and execution content is retained in the encrypted
artifact. Source: the executed native API logs, model responses, process
controller records, evaluator outputs and independent replay of this session.
