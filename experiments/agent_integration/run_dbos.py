"""Control a real DBOS Agent SIGKILL check and preserve complete evidence."""

import argparse
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent


def invoke(root, suffix, *, resume=False, fault=False, arm="dbos"):
    root.mkdir(parents=True, exist_ok=True)
    marker = root / "marker.json"
    marker.unlink(missing_ok=True)
    command = [sys.executable, str(HERE / f"{arm}_agent.py"), "--case", str(root)]
    if resume:
        command.append("--resume")
    if fault:
        command.append("--pause-after-reserve")
    evidence = None
    started = time.monotonic()
    with (root / f"{suffix}.log").open("w") as log:
        child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                 env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        while child.poll() is None:
            if fault and marker.exists():
                try:
                    item = json.loads(marker.read_text())
                except json.JSONDecodeError:
                    item = {}
                if item.get("pid") == child.pid and item.get("point") == "after_reserve":
                    evidence = item
                    child.send_signal(signal.SIGKILL)
                    break
            if time.monotonic() - started > 150:
                child.kill()
                break
            time.sleep(0.02)
        code = child.wait(timeout=10)
    return {"returncode": code, "marker": evidence, "seconds": time.monotonic() - started}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--arm", choices=("dbos", "epochgate"), default="dbos")
    args = parser.parse_args()
    root = args.case.resolve()
    assert not root.exists(), "Use a new case directory"
    killed = invoke(root, "before-kill", fault=True, arm=args.arm)
    assert killed["returncode"] == -9 and killed["marker"], "SIGKILL marker not reached"
    resumed = invoke(root, "after-restart", resume=True, arm=args.arm)
    assert resumed["returncode"] == 0, "Native Agent recovery failed"
    result = json.loads((root / "result.json").read_text())
    with sqlite3.connect(root / "business.sqlite") as db:
        before = db.execute("SELECT * FROM calls ORDER BY seq").fetchall()
        effects = db.execute("SELECT key FROM effects ORDER BY key").fetchall()
    api_before = (root / "api_events.jsonl").read_text()
    replayed = invoke(root, "completed-replay", resume=True, arm=args.arm)
    with sqlite3.connect(root / "business.sqlite") as db:
        after = db.execute("SELECT * FROM calls ORDER BY seq").fetchall()
    evidence = {
        "killed": killed, "resumed": resumed, "clean_restart": replayed,
        "correct": result["score"]["correct"], "accepted_effects": len(effects),
        "clean_restart_unchanged": before == after,
        "target_replayed_requests": sum(row[3] == "replayed" for row in after),
        "native_recovery_log": "Recovering 1 workflows" in (root / "after-restart.log").read_text(),
        "arm": args.arm, "clean_restart_no_api": api_before == (root / "api_events.jsonl").read_text(),
        "usage": result["usage"],
    }
    (root / "recovery.json").write_text(json.dumps(evidence, indent=2))
    print(json.dumps(evidence, indent=2))
    assert evidence["correct"] and evidence["clean_restart_unchanged"] and evidence["clean_restart_no_api"]
    if args.arm == "dbos":
        assert evidence["native_recovery_log"]
    else:
        assert result["native_status"] == "completed" and result["native_epoch"] == 2
        assert not result["dbos_imported"]
    assert replayed["returncode"] == 0 and len(effects) == 3


if __name__ == "__main__":
    main()
