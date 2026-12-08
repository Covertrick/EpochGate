# Lease expiry and reordered fault follow-up

The original record remains unchanged: 24 short runs completed; the intended
two-hour run stopped at 5,267.43 seconds. The durable ledger puts the last lease
renewal at 12:00:54 and expiry at 12:05:54 (CST). The Mac power log records
sleep from 12:01:00 to 12:11:28. At 12:11:31 the worker returned `Worker lease
lost`. Its checkpoint still held one confirmed order and the original second
release deadline. The controller only replaced workers after scripted kills;
it treated this different exit as final.

The revised controller can replace an exited worker after verifying that its
reported PID, owner and epoch match the expired durable lease. A replacement
claims a new epoch, loads the same checkpoint and keeps both release times.
An expired worker cannot clear a saved wait and proceed to a write just because
the business deadline also passed while it was paused. Lease duration remains
five minutes in both real-model follow-up runs. Generic errors and mismatched
owners are not automatically retried. This tests local supervised replacement;
it does not introduce fencing guarantees for arbitrary external providers.

| Follow-up | Required exposure and acceptance |
|---|---|
| Previously missed repeated interruption | Rerun `4815c06_3` from the same checkpoint. Arm both commit cuts after the first interruption, regardless of which write occurs first. Require all three SIGKILL events, a matching native score, and an unchanged business target. |
| Two-hour workflow | Rerun `4815c06_2` from the same initial state. Keep the real one-hour and two-hour release times and five scripted SIGKILL events. During the second wait, pause the worker using SIGSTOP for longer than its five-minute lease, then SIGCONT. Require the expired worker to retire and its replacement to continue under a new epoch, with no order replay or deadline reset, and pass the native score. |

The test uses process suspension to reproduce the renewal gap while the model
broker, controller and provider remain awake. An idle-sleep assertion keeps
the host available during the long measurement. This is not a second hardware
sleep test. Most elapsed time is spent waiting for the declared releases.

Before paid runs, a short native preflight uses retained model proposals with
no fresh model calls. Its short lease and release intervals test the failure
path quickly. The two fresh follow-up executions share a conservative CNY 0.50
ceiling. Results are reported separately from the original data, with independent
native API replay, checkout and cart audits, and the timing of actual exposure.
