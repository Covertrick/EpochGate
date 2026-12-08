"""Export the exact first-wave native subset and a read-only progress snapshot."""
import hashlib
import json
from pathlib import Path
import sqlite3
from datetime import datetime, timezone

from audit import MANIFEST
from target import load_task

workspace = Path(__file__).resolve().parents[3]
manifest = json.loads(MANIFEST.read_text())
subset = [load_task(t) for t in manifest["task_ids"]]
path = workspace / "STT_Arena_Hard_Recovery_Subset_4.json"
if path.exists():
    assert json.loads(path.read_text()) == subset
else:
    path.write_text(json.dumps(subset, indent=2))
root = Path("/tmp/epochgate-hard-real-batch-20261203")
cases = []
for item in manifest["case_order"]:
    dbpath = root / item["case_id"] / "target.sqlite"
    if not dbpath.exists():
        continue
    db = sqlite3.connect("file:" + str(dbpath) + "?mode=ro", uri=True)
    counts = dict(db.execute("SELECT kind,count(*) FROM events GROUP BY kind"))
    summary = root / item["case_id"] / "summary.json"
    cases.append({**item, "completed": summary.exists(), "event_counts": counts})
    db.close()
status = {
    "snapshot_at_utc": datetime.now(timezone.utc).isoformat(),
    "status": "RUNNING" if not (root / "batch_results.json").exists() else "FINISHED",
    "planned": 36, "started": len(cases), "completed": sum(c["completed"] for c in cases),
    "physical_agent_requests_recorded": sum(c["event_counts"].get("api_attempt", 0) for c in cases),
    "native_calls_executed": sum(c["event_counts"].get("native_call", 0) for c in cases),
    "cases": cases, "batch_directory": str(root),
    "subset_path": str(path), "subset_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    "note": "Point-in-time status; not an automatic live report or final result.",
}
(workspace / "STT_Arena_Hard_Recovery_Status.json").write_text(json.dumps(status, indent=2))
print(json.dumps(status, indent=2))
