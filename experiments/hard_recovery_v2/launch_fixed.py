"""Fix the process import path; retain the zero-provider-call startup batch."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import batch as base
from bridge import HERE, V4
from target import Target, load_task

integration = str(V4.parent / "agent_integration")
os.environ["PYTHONPATH"] = integration + os.pathsep + os.environ.get("PYTHONPATH", "")
sys.path.insert(0, integration)
from config import load_config
assert load_config(), "Provider credential configuration missing"
old_root = base.ROOT
prior = json.loads((old_root / "manifest.json").read_text())
assert all(json.loads(p.read_text())["physical_model_calls"] == 0
           for p in old_root.glob("*/summary.json")), "Not a zero-call startup repair"
assert len(list(old_root.glob("*/summary.json"))) == 6
base.ROOT = Path("/tmp/epochgate-hard-output-diagnostic-fixed-20261203")
assert not base.ROOT.exists(), "Do not overwrite the repaired diagnostic batch"
for name in ("target", "worker", "harness_worker", "controller"):
    p = subprocess.run([sys.executable, str(HERE / (name+".py")), "--help"],
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
assert all(base.digest(Path(p)) == h for p,h in prior["source_sha256"].items())
base.ROOT.mkdir()
manifest = {**prior, "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
    "startup_repair": "Supply agent_integration in PYTHONPATH to all processes",
    "previous_zero_provider_call_batch": str(old_root),
    "source_sha256": {**prior["source_sha256"], str(Path(__file__).resolve()): base.digest(Path(__file__))}}
(base.ROOT / "manifest.json").write_text(json.dumps(manifest, indent=2))
(base.WORKSPACE / "STT_Arena_Hard_Output_Diagnostic_Fixed_Manifest.json").write_text(json.dumps(manifest, indent=2))
started = time.time()
results = []
with ThreadPoolExecutor(max_workers=2) as pool:
    for f in as_completed([pool.submit(base.run, x) for x in manifest["case_order"]]):
        results.append(f.result())
        (base.ROOT / "progress.json").write_text(json.dumps(
            {"completed":len(results),"total":6,"results":results},indent=2))
        print(json.dumps(results[-1]),flush=True)
assert all(base.digest(Path(p)) == h for p,h in manifest["source_sha256"].items())
(base.ROOT / "batch_results.json").write_text(json.dumps(
    {"wall_seconds":time.time()-started,"attempts":results,"source_freeze_verified_after_batch":True},indent=2))
