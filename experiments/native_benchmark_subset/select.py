"""Select native hard tasks by metadata and a fixed seed, without Agent calls."""

import hashlib
import json
from pathlib import Path
import sys

workspace = Path(__file__).resolve().parents[3]
source = Path("/tmp/epochgate-stt-arena-data-20261203.jsonl")
rows = [json.loads(line) for line in source.read_text().splitlines()]
previous = json.loads((workspace / "Dynamic_Recovery_Formal_Manifest.json").read_text())
excluded = set(previous["excluded_prior_development_ids"]) | set(previous["task_ids"])
excluded.update(x["task_id"] for x in json.loads(
    (workspace / "Dynamic_Recovery_V4_Candidate_Audit.json").read_text()))
excluded.update({"task_007", "task_128", "task_195", "task_197", "task_188", "task_225"})
seed = "STT-Arena-hard-subset-v1-20261203"
rank = lambda task: hashlib.sha256((seed + "\t" + task["task_id"]).encode()).hexdigest()
pool = [task for task in rows if task["difficulty"] == "hard" and task["task_id"] not in excluded]
categories = sorted({task["conflict_type"] for task in pool})
selected = [min((task for task in pool if task["conflict_type"] == category), key=rank)
            for category in categories]
selected_ids = {task["task_id"] for task in selected}
selected += sorted((task for task in pool if task["task_id"] not in selected_ids),
                   key=rank)[:12 - len(selected)]
selected.sort(key=lambda task: (task["conflict_type"], rank(task)))
out = workspace / "STT_Arena_Hard_Subset_12.json"
if out.exists():
    assert json.loads(out.read_text()) == selected, "Never replace an already selected subset."
else:
    out.write_text(json.dumps(selected, indent=2))
sys.path.insert(0, "/tmp/epochgate-recheck-stt-arena-20261203")
from evaluation.io_utils import load_benchmark_items
normalized = load_benchmark_items(str(out))
assert len(normalized) == 12
assert all(a["environment"]["class_code"] == b["env_code"].strip() and
           a["environment"]["init_config"] == b["init_config"] and
           a["check_config"]["check_functions"] == b["check_functions"]
           for a, b in zip(normalized, selected))
manifest = {
    "status": "Selected and readable by the official evaluator; no Agent runs yet",
    "dataset_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    "seed": seed, "selection": "One hard instance per conflict type, then three further hash-ranked "
        "hard instances. Exclude known prior Agent/development/manual-review instances. "
        "Do not filter by prior static validity, model success or custom recovery-cutpoint feasibility.",
    "hard_population": sum(task["difficulty"] == "hard" for task in rows),
    "eligible_hard_count": len(pool), "excluded_ids": sorted(excluded),
    "subset_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
    "native_fields_preserved": True, "official_input_normalization_passed": True,
    "tasks": [{"task_id": task["task_id"], "difficulty": task["difficulty"],
               "conflict_type": task["conflict_type"], "tool_count": len(task["tools"]),
               "check_count": len(task["check_functions"]), "user_query": task["user_query"]}
              for task in selected],
    "evaluation": "Use native dynamic triggers, native user simulator and official check functions. "
        "Pass@1, max_steps=50, max_workers=2; retain every error/failure. No custom interrupt "
        "extension or target semantic guards in the native benchmark score.",
    "scope": "A 12-task stratified hard subset, not the full benchmark or random representative sample",
}
(workspace / "STT_Arena_Hard_Subset_12_Manifest.json").write_text(json.dumps(manifest, indent=2))
print(json.dumps(manifest, indent=2))
