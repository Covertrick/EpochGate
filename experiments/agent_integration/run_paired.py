"""Run the predeclared eight-case acceptance batch and audit raw evidence."""

import argparse
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

from config import load_config
from run_dbos import HERE, invoke


def audit(root, arm, condition, repetition):
    result = json.loads((root / "result.json").read_text())
    events = [json.loads(line) for line in (root / "api_events.jsonl").read_text().splitlines()]
    messages = json.loads((root / "messages.json").read_text())
    tool_calls = [{"name": part["tool_name"], "args": part["args"]}
                  for message in messages for part in message["parts"]
                  if part["part_kind"] == "tool-call"]
    with sqlite3.connect(root / "business.sqlite") as db:
        calls = db.execute("SELECT tool,args,status FROM calls ORDER BY seq").fetchall()
        effects = db.execute("SELECT key,payload,receipt FROM effects ORDER BY key").fetchall()
    accepted = sum(status == "accepted" for _, _, status in calls)
    repeated = sum(status == "replayed" for _, _, status in calls)
    if arm == "epochgate":
        assert not result["dbos_imported"]
        assert not (root / "dbos.sqlite").exists()
        assert result["native_status"] == "completed"
        status = result["native_status"]
        epoch = result["native_epoch"]
    else:
        with sqlite3.connect(root / "dbos.sqlite") as db:
            status = db.execute("SELECT status FROM workflow_status WHERE workflow_uuid='real-agent'").fetchone()[0]
        assert status == "SUCCESS"
        epoch = None
    assert result["score"]["correct"] and accepted == 3 and len(effects) == 3
    assert all(hashlib.sha256(f"{key}:{payload}".encode()).hexdigest() == receipt
               for key, payload, receipt in effects)
    assert repeated == (1 if condition == "lost_receipt" else 0)
    assert not any(status not in {"accepted", "replayed"} for _, _, status in calls)
    row = {
        "arm": arm, "condition": condition, "repetition": repetition,
        "correct": result["score"]["correct"], "accepted_effects": accepted,
        "duplicate_accepted_effects": accepted - len(effects),
        "safe_target_replays": repeated, "native_status": status, "native_epoch": epoch,
        "physical_api_attempts": sum(item["kind"] == "attempt" for item in events),
        "physical_api_responses": sum(item["kind"] == "response" for item in events),
        "physical_input_tokens": sum(item.get("input_tokens", 0) for item in events),
        "physical_output_tokens": sum(item.get("output_tokens", 0) for item in events),
        "logical_usage": result["usage"], "tool_trajectory": tool_calls,
        "case_directory": root.name,
    }
    (root / "audit.json").write_text(json.dumps(row, indent=2, default=str))
    return row


def run_case(root, arm, condition, repetition):
    started = time.monotonic()
    if condition == "lost_receipt":
        killed = invoke(root, "before-kill", fault=True, arm=arm)
        assert killed["returncode"] == -9 and killed["marker"]
        recovered = invoke(root, "after-restart", resume=True, arm=arm)
        assert recovered["returncode"] == 0
    else:
        killed = None
        recovered = invoke(root, "normal", arm=arm)
        assert recovered["returncode"] == 0
    with sqlite3.connect(root / "business.sqlite") as db:
        calls_before = db.execute("SELECT * FROM calls ORDER BY seq").fetchall()
    api_before = (root / "api_events.jsonl").read_bytes()
    clean = invoke(root, "completed-replay", resume=True, arm=arm)
    with sqlite3.connect(root / "business.sqlite") as db:
        calls_after = db.execute("SELECT * FROM calls ORDER BY seq").fetchall()
    assert clean["returncode"] == 0 and calls_before == calls_after
    assert api_before == (root / "api_events.jsonl").read_bytes()
    row = audit(root, arm, condition, repetition)
    row["seconds_including_clean_restart"] = time.monotonic() - started
    row["clean_restart_unchanged"] = True
    row["processes"] = {"killed": killed, "completed": recovered, "clean": clean}
    if condition == "lost_receipt" and arm == "dbos":
        assert "Recovering 1 workflows" in (root / "after-restart.log").read_text()
    (root / "audit.json").write_text(json.dumps(row, indent=2, default=str))
    return row


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    assert not root.exists(), "Use a new output directory"
    root.mkdir(parents=True)
    load_config()
    files = sorted(HERE.glob("*.py")) + [HERE / "README.md"]
    hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    manifest = {
        "protocol": "paired-agent-v2", "date": "2026-12-02", "task_count": 1,
        "repetitions": 2, "conditions": ["normal", "lost_receipt"],
        "arms": ["dbos", "epochgate"], "source_sha256": hashes,
        "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        "packages": {name: version(name) for name in ("dbos", "pydantic-ai-slim", "openai")},
    }
    (root / "protocol.json").write_text(json.dumps(manifest, indent=2))
    rows = []
    for repetition in (1, 2):
        for condition in ("normal", "lost_receipt"):
            # Reverse arm order on repetition two to reduce systematic ordering.
            for arm in (("dbos", "epochgate") if repetition == 1 else ("epochgate", "dbos")):
                name = f"{arm}-{condition}-{repetition}"
                print(json.dumps({"starting": name}), flush=True)
                row = run_case(root / name, arm, condition, repetition)
                rows.append(row)
                (root / "partial_results.json").write_text(json.dumps(rows, indent=2, default=str))
                print(json.dumps({"completed": name, "correct": row["correct"],
                                  "physical_api_attempts": row["physical_api_attempts"]}), flush=True)
    assert hashes == {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    (root / "results.json").write_text(json.dumps(rows, indent=2, default=str))
    print(json.dumps({"completed_cases": len(rows), "all_correct": all(row["correct"] for row in rows)}))


if __name__ == "__main__":
    main()
