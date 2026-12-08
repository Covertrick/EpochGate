"""Verify the public research snapshot without native data or paid inference."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs/research/20261209"
SUITES = {
    "runtime": [
        "packages/runtime/tests/test_durable_agent.py",
        "packages/runtime/tests/test_fault_recovery.py",
        "packages/runtime/tests/test_publish_contract.py",
        "packages/runtime/tests/test_publish_process_kill.py",
        "packages/runtime/tests/test_contracts.py",
        "packages/runtime/tests/test_m4_contract.py",
        "packages/runtime/tests/test_verdict.py",
        "packages/runtime/tests/test_obligations.py",
    ],
    "journal": ["experiments/agent_integration/test_journal.py"],
    "obligation": [
        "experiments/obligation_pilot/test_goal_intake.py",
        "experiments/obligation_pilot/test_live.py",
        "experiments/obligation_pilot/test_feedback.py",
        "experiments/obligation_pilot/test_recovery_state.py",
    ],
    "complex": [
        "experiments/complex_recovery/test_durable.py",
        "experiments/complex_recovery/test_analysis.py",
    ],
}


def verify_hashes():
    manifest = json.loads((DOCS / "source_manifest.json").read_text())
    total = 0
    for group, base in (
        ("source_sha256", REPO),
        ("followup_frozen_sources", REPO),
        ("aggregate_report_sha256", DOCS),
    ):
        for name, expected in manifest[group].items():
            path = base / name
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise SystemExit(f"Snapshot hash mismatch: {path}")
            total += 1
    print(f"PASS: {total} source/report hash checks", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=SUITES, action="append")
    parser.add_argument("--output", type=Path, help="New directory for full test logs.")
    args = parser.parse_args()
    verify_hashes()
    output = args.output or Path(tempfile.mkdtemp(prefix="epochgate-snapshot-checks-"))
    output.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(REPO / "packages/runtime/src"), str(REPO / "src")]
    )
    failures = []
    results = {}
    for name in args.suite or SUITES:
        log = output / f"{name}.log"
        command = [
            sys.executable, "-m", "pytest", *SUITES[name],
            "-q", "-p", "no:cacheprovider",
        ]
        with log.open("wb") as stream:
            result = subprocess.run(command, cwd=REPO, env=env, stdout=stream, stderr=subprocess.STDOUT)
        results[name] = {"exit_code": result.returncode, "log": str(log), "command": command}
        print(f"{name}: {'PASS' if result.returncode == 0 else 'FAIL'} — {log}", flush=True)
        if result.returncode:
            failures.append(name)
    (output / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    if failures:
        raise SystemExit(f"Failed suites: {', '.join(failures)}; inspect full logs.")
    print("All selected offline suites passed. No live benchmark was launched.")


if __name__ == "__main__":
    main()
