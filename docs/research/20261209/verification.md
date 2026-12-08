# Snapshot verification — 9 December 2026

No paid model request or native benchmark experiment was launched for this
commit. Existing results are retained rather than rerun.

| Offline suite | Passing cases |
| --- | ---: |
| Durable runtime, process death, publication, contracts and verdicts | 40 |
| Restored original obligation qualification | 36 |
| Goal intake, shared gate, repair feedback and persisted recovery | 58 |
| Multi-tool effect reconciliation and dependency/repair analysis | 13 |
| Model/tool journal replay using scripted model fixtures | 6 |
| **Total** | **153** |

All five suites passed in fresh Python processes on macOS with Python 3.12.16.
The environment was rebuilt for this verification; it is not claimed to be
identical to the historical live environments. `pip check` found no broken
dependencies. The verifier requirements pin the test runner, journal adapter
and model SDK used here; runtime dependencies follow the existing package
specification.

The staged Git tree was then exported to an independent temporary directory.
The public `experiments/recovery_snapshot/verify.py` entry point passed all
153 cases and 304 hash checks there, without the excluded local benchmark
inputs. This validates the standalone mechanism-check instructions; it does
not make the historical live runs fully portable.

The snapshot also passed:

- 241 source/configuration/documentation hashes, 43 hashes tied to the
  7 December follow-up source freeze, and 20 copied aggregate-report hashes.
- Python parsing for every selected source, preserving existing UTF-8 BOMs.
- Checks that the new index links resolve to included source and documentation.

The ledger tests are restored byte-for-byte from
`EpochGate_Obligation_Binding_Artifact_20261204.zip`,
`qualification/test_obligation_binding.py`; their SHA-256 is recorded in the
manifest. They cover necessary repeated effects, harmful duplication,
unknown outcomes, confirmed receipt recovery after process death, conservative
absence handling, stale observations and concurrent reservation limits.

The existing runtime pytest configuration emits a warning about the unset
async fixture loop scope. There were no failing tests.

The whitespace check preserves the copied CSV files' CRLF endings and the
historical validation report's intentional Markdown hard line breaks.
Source files and new documentation passed the remaining diff checks.

The historical STT-Arena source/data paths are absent on this machine, so
`evidence_recovery/test_evidence.py` and related native STT-Arena suites were
not rerun. Those checks require externally supplied benchmark assets.
The standalone snapshot verifier intentionally includes only suites that
use synthetic fixtures and scripted models. Native AppWorld/UndoBench result
reproduction and claims about general recovery effectiveness remain outside
this software verification.
