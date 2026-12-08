"""Freeze held-out data, executable sources, dependencies, and acceptance evidence."""

from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess

from controller import split
from target import DATA, SOURCE, load_task

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WORKSPACE = REPO.parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_paths():
    paths = list(HERE.glob("*.py")) + [HERE / "protocol.md"]
    paths += list((REPO / "experiments/agent_integration").glob("*.py"))
    paths += list((REPO / "packages/runtime/src/epochgate_runtime").rglob("*.py"))
    return sorted(set(paths))


def verify(manifest):
    for name, expected in manifest["source_sha256"].items():
        if digest(REPO / name) != expected:
            raise RuntimeError(f"Frozen source changed: {name}")
    if digest(DATA) != manifest["dataset_sha256"]:
        raise RuntimeError("Frozen dataset changed")


def main():
    out = HERE / "results/v2/freeze.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        verify(json.loads(out.read_text()))
        print("Existing freeze verified; not overwritten.")
        return
    evidence = {}
    # The old film task has an underspecified date in its native profile. Do not
    # condition integration acceptance on business success or crash reachability.
    for task_id in ("task_075", "task_222", "task_185"):
        for arm in ("epochgate", "dbos", "harness"):
            path = HERE / "results/dev_directory_v2" / f"{task_id}_normal_{arm}" / "summary.json"
            value = json.loads(path.read_text())
            if not value["result_saved"] or value["worker_exit"] != 0:
                raise RuntimeError(f"Corrected user-channel run incomplete: {path.parent.name}")
            replies = [e for e in value["events"] if e["kind"] == "user_reply"]
            if task_id == "task_075" and not any(e["kind"] == "identifier_directory" for e in value["events"]):
                raise RuntimeError(f"Identity directory not exercised: {path.parent.name}")
            evidence[str(path.relative_to(REPO))] = digest(path)
    # A dedicated old-task acceptance case must exercise the native user channel
    # in every arm. No task success threshold is used for this check.
    for arm in ("epochgate", "dbos", "harness"):
        path = HERE / "results/dev_user_v2" / f"task_075_normal_{arm}" / "summary.json"
        value = json.loads(path.read_text())
        if not any(e["kind"] == "user_reply" for e in value["events"]):
            raise RuntimeError("Native user channel acceptance incomplete")
        evidence[str(path.relative_to(REPO))] = digest(path)
    for scenario in ("after", "revoke", "change"):
        for arm in ("epochgate", "dbos", "harness"):
            path = HERE / "results/dev_recovery_v2" / f"task_001_{scenario}_{arm}" / "summary.json"
            value = json.loads(path.read_text())
            error = path.with_name("worker_error.txt")
            budget_stop = error.exists() and (
                "UsageLimitExceeded" in error.read_text() or "Shared physical API budget exhausted" in error.read_text())
            budget_stop = budget_stop or any(
                e["kind"] == "agent_budget_denial" and
                (e["physical_calls"] >= 16 or e["observed_total_tokens"] >= 160000)
                for e in value["events"])
            if not value["crashed"] or (
                    not budget_stop and (not value["result_saved"] or value["worker_exit"] != 0)):
                raise RuntimeError(f"Development recovery acceptance incomplete: {path.parent.name}")
            if arm == "harness" and not budget_stop:
                result = json.loads(path.with_name("result.json").read_text())
                if result.get("native_result", {}).get("finish_reason") != "completed":
                    raise RuntimeError("Native Harness run did not complete")
            evidence[str(path.relative_to(REPO))] = digest(path)
    for path in (HERE / "results/mechanisms_v2").glob("*/summary.json"):
        value = json.loads(path.read_text())
        if value["worker_exit"] != 0:
            raise RuntimeError("Mechanism acceptance failed")
        count = sum(e.get("successful_write", False) for e in value["events"])
        expected = (1 if value["scenario"] == "revoke" else 0 if
                    value["scenario"] == "before" and value["arm"] == "epochgate_action" else 2)
        if count != expected:
            raise RuntimeError("Unexpected mechanism effect count")
        evidence[str(path.relative_to(REPO))] = digest(path)
    for arm in ("epochgate_action", "call4agents"):
        path = HERE / "results/mechanisms_pending" / f"task_001_pending_{arm}" / "summary.json"
        value = json.loads(path.read_text())
        if value["worker_exit"] != 0 or not value["crashed"] or any(
                e.get("successful_write", False) for e in value["events"]):
            raise RuntimeError("Unresolved pending mechanism acceptance failed")
        result = json.loads(path.with_name("result.json").read_text())
        last = result["outcomes"][-1]
        if arm == "call4agents" and last.get("held") != "EffectInDoubt":
            raise RuntimeError("Native Call4Agents did not hold uncertain effect")
        if arm == "epochgate_action" and last.get("evidence") != "UNKNOWN":
            raise RuntimeError("EpochGate did not retain effect uncertainty")
        evidence[str(path.relative_to(REPO))] = digest(path)
    tasks = split()
    evidence[str((HERE / "results/contract_v2.log").relative_to(REPO))] = digest(HERE / "results/contract_v2.log")
    manifest = {
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "phase": "Held-out pilot; no task replacement or success-based tuning",
        "version": "v2_native_user_channel",
        "excluded_task_ids": ["task_001", "task_075", "task_222", "task_185"],
        "invalid_v1_archive": "Dynamic_Recovery_Invalid_Input_V1.zip",
        "invalid_v1_archive_sha256": digest(WORKSPACE / "Dynamic_Recovery_Invalid_Input_V1.zip"),
        "user_channel": {"native_profile_only": True, "physical_request_limit": 8,
                         "total_token_limit": 32000, "max_output_tokens": 512,
                         "model": "deepseek-chat", "temperature": 0, "automatic_retries": 0},
        "identifier_directory": "Shared public identity-only extension; not unmodified STT-Arena.",
        "held_out_tasks": [{k: t[k] for k in ("task_id", "difficulty", "user_query")} for t in tasks],
        "task_sha256": {t["task_id"]: hashlib.sha256(
            json.dumps(t, sort_keys=True, ensure_ascii=False).encode()).hexdigest() for t in tasks},
        "source_sha256": {str(p.relative_to(REPO)): digest(p) for p in source_paths()},
        "dataset_sha256": digest(DATA),
        "stt_revision": subprocess.check_output(
            ["git", "-C", str(SOURCE), "rev-parse", "HEAD"], text=True).strip(),
        "harness_reference_revision": subprocess.check_output(
            ["git", "-C", str(WORKSPACE / "baseline_research_20261203/harness_source"),
             "rev-parse", "HEAD"], text=True).strip(),
        "installed_versions": {name: importlib.metadata.version(name) for name in
            ("dbos", "pydantic-ai-slim", "openai", "call4agents", "deepseek-harness-sdk",
             "deepseek-harness-runtime-bin")},
        "development_evidence_sha256": evidence,
        "arms": ["epochgate", "dbos", "harness"],
        "scenarios": ["normal", "after", "revoke", "change"],
        "planned_runs": 36,
        "independent_task_instances": 3,
    }
    out.write_text(json.dumps(manifest, indent=2))
    (out.parent / "held_out_tasks.json").write_text(json.dumps(tasks, indent=2))
    print(json.dumps({"freeze": str(out), "tasks": [t["task_id"] for t in tasks]}))


if __name__ == "__main__":
    main()
