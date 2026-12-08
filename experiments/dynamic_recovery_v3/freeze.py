"""Immutable V3 executable/data/dependency freeze, after development acceptance."""

from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess

from contracts import HELD_OUT, MODEL_CALL_LIMIT, MODEL_TOKEN_LIMIT, BUSINESS_CALL_LIMIT, TOTAL_TOOL_LIMIT
from target import DATA, SOURCE, load_task

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WORKSPACE = REPO.parent
OUT = Path("/tmp/epochgate-v3-pilot")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def paths():
    return sorted(set(list(HERE.glob("*.py")) + [HERE / "protocol.md"]
        + list((REPO / "experiments/agent_integration").glob("*.py"))
        + list((REPO / "packages/runtime/src/epochgate_runtime").rglob("*.py"))))


def verify(manifest):
    for name, sha in manifest["source_sha256"].items():
        if digest(REPO / name) != sha:
            raise RuntimeError("Frozen V3 source changed: " + name)
    if digest(DATA) != manifest["dataset_sha256"]:
        raise RuntimeError("Frozen dataset changed")
    for name, version in manifest["installed_versions"].items():
        if importlib.metadata.version(name) != version:
            raise RuntimeError("Frozen dependency changed: " + name)
    for name, sha in manifest["stt_source_sha256"].items():
        if digest(SOURCE / name) != sha:
            raise RuntimeError("Native STT support source changed: " + name)


def main():
    OUT.mkdir(exist_ok=True)
    path = OUT / "freeze.json"
    if path.exists():
        verify(json.loads(path.read_text()))
        print("Existing V3 freeze verified.")
        return
    tests = Path("/tmp/epochgate-v3-contract-tests-final.log")
    if "13 passed" not in tests.read_text():
        raise RuntimeError("Contract acceptance missing")
    evidence = {str(tests): digest(tests)}
    for scenario in ("normal", "after", "revoke", "change"):
        for arm in ("epochgate", "dbos", "harness"):
            p = Path("/tmp/epochgate-v3-development") / f"task_001_{scenario}_{arm}" / "summary.json"
            value = json.loads(p.read_text())
            events = value["events"]
            if not any(e.get("substantive_write") for e in events):
                raise RuntimeError("Development did not execute substantive effects: " + str(p))
            if scenario != "normal" and not value["crashed"]:
                raise RuntimeError("Native crash/resumption was not exercised: " + str(p))
            # Budget exhaustion is an observed outcome, not a hidden exclusion.
            if not value["loop_completed"] and not any(e["kind"] == "agent_budget_denial" for e in events):
                raise RuntimeError("Unexplained development loop failure: " + str(p))
            evidence[str(p)] = digest(p)
    manifest = {
        "version": "v3_reviewed_effect_contracts",
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Two-task held-out pilot; no broad benchmark or superiority claim",
        "task_ids": list(HELD_OUT),
        "held_out_tasks": [{"task_id": t, "difficulty": load_task(t)["difficulty"]} for t in HELD_OUT],
        "arms": ["epochgate", "dbos", "harness"],
        "scenarios": ["normal", "after", "revoke", "change"],
        "planned_runs": 24,
        "model": "deepseek-chat", "temperature": 0, "max_output_tokens": 1024,
        "physical_limits": {"agent_requests": MODEL_CALL_LIMIT, "agent_observed_tokens": MODEL_TOKEN_LIMIT,
                            "business_requests": BUSINESS_CALL_LIMIT, "all_tool_requests": TOTAL_TOOL_LIMIT},
        "dataset_sha256": digest(DATA),
        "source_sha256": {str(p.relative_to(REPO)): digest(p) for p in paths()},
        "stt_revision": subprocess.check_output(["git", "-C", str(SOURCE), "rev-parse", "HEAD"], text=True).strip(),
        "stt_source_sha256": {str(p.relative_to(SOURCE)): digest(p)
                             for p in sorted((SOURCE / "utils").glob("*.py"))},
        "installed_versions": {n: importlib.metadata.version(n) for n in (
            "dbos", "pydantic-ai-slim", "openai", "deepseek-harness-sdk", "deepseek-harness-runtime-bin")},
        "task_sha256": {t: hashlib.sha256(json.dumps(load_task(t), sort_keys=True,
                                                   ensure_ascii=False).encode()).hexdigest() for t in HELD_OUT},
        "development_evidence_sha256": evidence,
        "eligibility_sha256": digest(WORKSPACE / "Dynamic_Recovery_V3_Eligibility.json"),
        "no_task_replacement": True,
    }
    path.write_text(json.dumps(manifest, indent=2))
    (WORKSPACE / "Dynamic_Recovery_V3_Freeze.json").write_text(path.read_text())
    (WORKSPACE / "Dynamic_Recovery_V3_Protocol.md").write_text((HERE / "protocol.md").read_text())
    print(json.dumps({"freeze": str(path), "planned_runs": 24}, indent=2))


if __name__ == "__main__":
    main()
