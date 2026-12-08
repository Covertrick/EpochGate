"""Publish verified local test evidence; never starts workers or calls models."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
OUTPUT = WORKSPACE / "EpochGate_Recovery_Implementation_Validation.json"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def suite(path):
    path = Path(path)
    root = ET.parse(path).getroot()
    cases = [{"name": node.get("name"), "seconds": float(node.get("time", 0)),
              "passed": not any(node.find(tag) is not None for tag in ("failure", "error", "skipped"))}
             for node in root.iter("testcase")]
    assert cases and all(case["passed"] for case in cases), path
    return {"junit_sha256": sha(path), "passed": len(cases), "cases": cases}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--acceptance", type=Path, required=True)
    parser.add_argument("--durable", type=Path, required=True)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--traces", type=Path, required=True)
    args = parser.parse_args()
    suites = {name: suite(getattr(args, name)) for name in ("acceptance", "durable", "journal")}
    manifest_path = WORKSPACE / "STT_Arena_Authority_Diagnostic_Manifest.json"
    manifest = json.loads(manifest_path.read_text())
    checks = {path: sha(path) == value for path, value in manifest["source_sha256"].items()}
    assert checks and all(checks.values()), "Frozen source mismatch"
    assert sha(manifest["dataset_path"]) == manifest["dataset_sha256"], "Dataset changed"
    tests = {case["name"] for case in suites["acceptance"]["cases"]}
    trace_data = {}
    selected_kinds = {
        "candidate_proposal", "receipt_attempt", "refresh_attempt", "evidence_decision",
        "business_dispatch_intent", "effect_resolution", "local_block", "candidate_outcome",
        "final_response_claim",
    }
    for path in sorted(args.traces.glob("*.json")):
        value = json.loads(path.read_text())
        if value["test"] not in tests:
            continue
        assert value["physical_model_calls"] == 0
        assert not any(e["kind"] == "api_attempt" for e in value["target"])
        trace_data[value["test"]] = {
            "full_trace_sha256": sha(path),
            "journal_event_counts": dict(Counter(row["kind"] for row in value["journal"])),
            "target_event_counts": dict(Counter(row["kind"] for row in value["target"])),
            "decisions": [r for r in value["journal"] if r["kind"] in selected_kinds],
            "public_inspections": [r for r in value["target"] if r["kind"] == "action_inspection"],
        }
    assert trace_data, "Expected controlled native-task traces"
    task = next(json.loads(line) for line in Path(manifest["dataset_path"]).open()
                if json.loads(line)["task_id"] == "task_009")
    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Model-free implementation validation on an exposed development task",
        "real_agent_evaluation": False, "physical_model_calls": 0,
        "repo_head": subprocess.check_output(["git", "-C", str(HERE.parents[1]), "rev-parse", "HEAD"],
                                             text=True).strip(),
        "suites": suites, "tests_passed_total": sum(s["passed"] for s in suites.values()),
        "prior_manifest_sha256": sha(manifest_path),
        "frozen_source_checks": checks, "frozen_source_count": len(checks),
        "dataset_sha256": manifest["dataset_sha256"],
        "task_id": task["task_id"], "native_env_sha256": hashlib.sha256(task["env_code"].encode()).hexdigest(),
        "new_source_sha256": {str(p.relative_to(WORKSPACE)): sha(p) for p in sorted(HERE.glob("*.py"))},
        "coverage": {"tool": "activate_generator_dispatch", "contract": "task009-generator-dispatch-v1",
                     "unmapped_writes": "UNKNOWN / NOT_DISPATCHED"},
        "trace_summaries": trace_data,
        "limitations": [
            "Controlled exceptions and reconstruction exercise crash boundaries; no new real-Agent or OS-kill batch.",
            "Scripted FunctionModel outputs test plumbing only, not reasoning or adaptation quality.",
            "Public inspection checks declared native predicates, not hidden conflict state or overall task fulfillment.",
            "No atomic check-and-commit or remote lease fence; native target guards remain necessary.",
            "Token budget uses observed gateway usage; unreported provider usage is unavailable.",
            "Only one write operation is covered; this adapter is not ready for whole-task effectiveness evaluation.",
            "Model final-response claims are logged but not automatically certified.",
        ],
    }
    OUTPUT.write_text(json.dumps(payload, indent=2) + "\n")
    print(json.dumps({"output": str(OUTPUT), "tests_passed": payload["tests_passed_total"],
                      "frozen_sources_unchanged": len(checks), "model_calls": 0}, indent=2))


if __name__ == "__main__":
    main()
