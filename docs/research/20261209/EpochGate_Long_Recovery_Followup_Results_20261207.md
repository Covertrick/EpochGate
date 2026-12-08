# EpochGate recovery follow-up: lease expiry and reordered interrupts

## Results

| Test | Native full success | Business complete | SIGKILL actual/planned | Independent replay | Model calls |
|---|---:|---:|---:|---:|---:|
| repeated_kills | 1/1 | 1/1 | 3/3 | 1/1 | 4 |
| two_hour | 1/1 | 1/1 | 5/5 | 1/1 | 4 |

- **Previously missed cutpoint:** PASS.
  Observed order: amazon.delete_product_from_cart → amazon.place_order → amazon.add_product_to_cart.
- **Two-hour workflow:** PASS.
  The worker pause lasted 300.60 seconds. A successor claiming the expired lease
  in a new epoch while preserving the original release deadline was
  verified.

The long-lived run lasted 2.001 real hours, including 1.997 hours blocked on declared releases. Nonwaiting elapsed time was 14.5 seconds; model HTTP time was 5.4 seconds and measured native API work was 1.2 seconds.

Fresh real-model requests: 8. Conservative cost:
CNY 0.064011; pending reservations:
CNY 0.000000 (CNY 0.50 ceiling).

## Comparison and limits

The original testing cohort is unchanged. It included one run with two of
three scheduled kills and one intended two-hour run that failed after the host
slept and its worker lease expired. This follow-up reruns only those two cases
using the same starting checkpoints and task constraints. It is a targeted
engineering check, not an expanded completion-rate experiment.

The follow-up models the missed heartbeat by suspending only the worker while
the controller and native AppWorld provider remain alive. It tests the
five-minute lease, local process replacement, original release deadlines
and native task completion; it does not repeat hardware sleep or provider
failure. Most wall time is spent waiting for test-defined releases. It does
not establish two hours of agent reasoning or general task reliability.

The JSON and CSV include per-run results. The encrypted artifact retains
process events, durable state, scoring, a no-model native preflight, model
usage and independent API replay. See the follow-up protocol for the
original power log times, test conditions and acceptance requirements.
