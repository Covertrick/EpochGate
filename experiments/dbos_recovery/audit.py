"""Recompute pilot outcomes from SQLite and verify native recovery evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

from pilot import CONDITIONS, read_target, score_rows, summarize
from worker import TASKS


def audit(output: Path) -> dict:
    metadata = json.loads((output / "metadata.json").read_text())
    protocol_hash = hashlib.sha256(Path(__file__).with_name("protocol.md").read_bytes()).hexdigest()
    assert metadata["protocol_sha256"] == protocol_hash, "Protocol changed after freeze"
    rows = [json.loads(line) for line in (output / "cases.jsonl").read_text().splitlines()]
    expected_cells = {
        (arm, task, condition)
        for arm in ["dbos", "epochgate"] for task in TASKS for condition in CONDITIONS
    }
    actual_cells = [(row["arm"], row["task"], row["condition"]) for row in rows]
    assert len(actual_cells) == len(set(actual_cells)), "Duplicate experiment cells"
    assert set(actual_cells) == expected_cells, "Missing or extra experiment cells"
    native_recoveries = 0
    accepted_effects = 0
    recomputed = []
    for row in rows:
        root = Path(row["case_dir"])
        accepted, log = read_target(root)
        result = json.loads((root / "result.json").read_text())
        fresh = score_rows(row["task"], row["condition"], accepted, log, result["output"])
        assert fresh["correct"] == row["score"]["correct"], f"Raw-score mismatch: {root}"
        with sqlite3.connect(root / "dbos.sqlite") as conn:
            status = conn.execute(
                "SELECT status FROM workflow_status WHERE workflow_uuid = 'pilot'"
            ).fetchone()
        assert status == ("SUCCESS",), f"Workflow not complete: {root}"
        faults = CONDITIONS[row["condition"]]
        assert len(row["processes"]) == len(faults) + 1
        for restart, fault in enumerate(faults):
            process = row["processes"][restart]
            assert process["returncode"] == -9 and process["observed"]["point"] == fault
            # Each SIGKILL must be followed by official DBOS launch recovery.
            restart_log = (root / f"process-{restart + 1}.log").read_text()
            assert "Recovering 1 workflows from application version acceptance-v1" in restart_log
            native_recoveries += 1
        assert row["replay_ok"]
        accepted_effects += len(accepted)
        recomputed.append(row)
    summary = summarize(recomputed)
    assert summary == json.loads((output / "summary.json").read_text()), "Summary mismatch"
    return {
        "audit_passed": True, "cells": len(rows), "native_recoveries": native_recoveries,
        "accepted_effects": accepted_effects, "protocol_sha256": protocol_hash,
        "summary": summary,
        "source_sha256": {
            name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
            for name in ["worker.py", "pilot.py", "audit.py", "requirements.lock"]
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    evidence = audit(args.output.resolve())
    (args.output / "audit.json").write_text(json.dumps(evidence, indent=2))
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
