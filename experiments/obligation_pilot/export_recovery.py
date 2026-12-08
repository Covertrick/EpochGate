"""Package real execution evidence using AppWorld's official encrypted bundle."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

from appworld.common.crypto import pack_bundle, bundle_file_list
from appworld.common.constants import PASSWORD, SALT
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_integration"))
from config import load_config
from recovery_state import atomic

WORKSPACE = Path(__file__).resolve().parents[3]
REPO = WORKSPACE / "EpochGate"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def export(session, output):
    stage = session.parent / (session.name + "-export")
    stage.mkdir(exist_ok=True)
    protected = stage / "protected"
    followup = json.loads((session / "protocol.json").read_text()).get("mode") == "followup"
    prefix = "EpochGate_Long_Recovery_Followup" if followup else "EpochGate_Long_Recovery"
    if followup:
        sessions = [session, Path("/tmp/epochgate-long-recovery-followup-preflight-20261207")]
    else:
        sessions = [session, Path("/tmp/epochgate-long-recovery-pilot-20261207"),
                    Path("/tmp/epochgate-long-recovery-pilot-r2-20261207")]
    for source in sessions:
        shutil.copytree(source, protected / source.name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    input_dirs = {}
    for source in sessions:
        for path in source.glob("*/case.protected.json"):
            case = json.loads(path.read_text())
            input_dirs[case["checkpoint"]] = Path(case["checkpoint"])
    for i, path in enumerate(input_dirs.values()):
        shutil.copytree(path, protected / "input_checkpoints" / str(i), dirs_exist_ok=True)
    atomic(protected / "input_paths.json",
           {str(i): str(path) for i, path in enumerate(input_dirs.values())})
    native = Path("/tmp/epochgate-appworld-pilot-20261204/experiments/outputs")
    for source in sessions:
        for path in source.glob("*/result.json"):
            row = json.loads(path.read_text())
            # Early pilot original output namespaces overlapped; their complete
            # retained API logs/scores plus separate replays are authoritative.
            if source == session or followup:
                p = native / row["experiment"] / "tasks" / row["task_id"]
                if p.exists():
                    shutil.copytree(p, protected / "native" / source.name / row["run_id"],
                                    dirs_exist_ok=True)
            replay = path.parent / "replay_verification.json"
            if replay.exists():
                info = json.loads(replay.read_text())
                p = native / info["experiment"] / "tasks" / row["task_id"]
                if p.exists():
                    shutil.copytree(p, protected / "native_replays" / source.name / row["run_id"],
                                    dirs_exist_ok=True)
    key = load_config().encode()
    for p in protected.rglob("*"):
        if p.is_file():
            assert key not in p.read_bytes(), "API credential detected in evidence"
    bundle = stage / "appworld_evidence.bundle"
    packed = pack_bundle(str(bundle), str(stage), ["protected"], PASSWORD, SALT)
    assert set(packed) == set(bundle_file_list(str(bundle), PASSWORD, SALT))
    for p in [output.with_suffix(ext) for ext in (".md", ".json", ".csv")]:
        shutil.copy2(p, stage / p.name)
    shutil.copy2(WORKSPACE / (prefix + "_Protocol_20261207.md"), stage)
    for p in (REPO / "experiments/obligation_pilot").glob("*.py"):
        dest = stage / "source/EpochGate/experiments/obligation_pilot" / p.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
    for directory in ("packages/runtime/src/epochgate_runtime", "experiments/agent_integration"):
        for p in (REPO / directory).glob("*.py"):
            if directory.endswith("agent_integration") and p.name != "config.py":
                continue
            dest = stage / "source/EpochGate" / directory / p.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
    shutil.copytree(session / "frozen", stage / "frozen", dirs_exist_ok=True)
    checks = stage / "verification"
    checks.mkdir(exist_ok=True)
    if followup:
        shutil.copy2("/tmp/epochgate-recovery-followup-tests-20261207.log", checks / "tests.log")
        shutil.copy2("/tmp/epochgate-recovery-followup-preflight-20261207.log", checks / "preflight.log")
    else:
        shutil.copy2("/tmp/epochgate-recovery-tests-r2-20261207.log", checks / "tests.log")
    records = []
    for source in sessions:
        events_path = source / "model/api_events.jsonl"
        if events_path.exists():
            records.extend(json.loads(line) for line in events_path.read_text().splitlines())
    cost = sum(e["cost_bound_cny"] for e in records if e["kind"] == "response")
    accounting = {
        "real_model_requests_including_pilots": sum(e["kind"] == "reserve" for e in records),
        "cost_bound_cny_including_pilots": cost,
        "total_cap_cny": 3.0, "offline_checks": 38,
        "pilot_1": "checkout recovered, receipt feedback omitted, incomplete",
        "pilot_2": "corrected runner, native full success",
        "pilot_original_native_output_namespace_overlap": True,
        "pilot_preserved_evidence": "complete API logs, local scores, model records and separate native replay"}
    if followup:
        accounting = {
            "real_model_requests": sum(e["kind"] == "reserve" for e in records),
            "cost_bound_cny": cost, "cap_cny": 0.5, "offline_test_count": 45,
            "preflight": "two native cases used previously captured proposals; zero model requests",
            "original_results_sha256": sha(WORKSPACE / "EpochGate_Long_Recovery_Results_20261207.json"),
            "original_artifact_sha256": sha(WORKSPACE / "EpochGate_Long_Recovery_Artifact_20261207.zip")}
    atomic(stage / "total_accounting.json", accounting)
    (stage / "README.md").write_text(
        "# Recovery qualification evidence\n\n"
        "Read the result report and protocol before interpreting the scores. "
        "The protected bundle contains benchmark task content and must be handled "
        "under AppWorld's data terms. Unpack it with the official AppWorld "
        "`appworld.common.crypto.unpack_bundle` API and official constants; "
        "do not publish plaintext task data.\n\n"
        "The source directory preserves the process controller, disposable worker, "
        "public-state reconciliation, analysis and export code. Frozen files are "
        "the exact execution revisions. The protected sessions retain input paths, "
        "checkpoint hashes, model messages, API logs, native scores and SIGKILL evidence.\n\n"
        "Independent verification uses `analyze_recovery.py --replay <run-directory>`. "
        "Install the same pinned AppWorld release/data, and map `native_root` and "
        "`checkpoint` in a copied case JSON to the locally restored paths first. "
        "Replay makes no model calls. Running the full experiment requires a "
        "DeepSeek credential and has a separate paid budget; it is not required "
        "to verify the retained API trajectories.\n\n"
        + ("This archive contains only the two new real-model runs and their separately "
           "labelled no-model preflight. The earlier failed long execution and batch "
           "are recorded in the original recovery artifact, identified by hash.\n"
           if followup else "The two pilot sessions initially shared a native output namespace. "
        "Their separately retained API logs, local scores and subsequent independent "
        "replays preserve both outcomes. Original final simulator output for the "
        "first pilot is not claimed to survive that overlap.\n"))
    members = [p for p in stage.rglob("*") if p.is_file() and
               "protected" not in p.relative_to(stage).parts and p.name != "SHA256SUMS.json"]
    for p in members:
        assert key not in p.read_bytes()
    manifest = {str(p.relative_to(stage)): sha(p) for p in members}
    atomic(stage / "SHA256SUMS.json", manifest)
    archive = WORKSPACE / (prefix + "_Artifact_20261207.zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for p in members + [stage / "SHA256SUMS.json"]:
            z.write(p, str(p.relative_to(stage)))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert all(hashlib.sha256(z.read(name)).hexdigest() == value for name, value in manifest.items())
    atomic(WORKSPACE / (prefix + "_Delivery_20261207.json"), {
        "archive": archive.name, "bytes": archive.stat().st_size, "sha256": sha(archive),
        "encrypted_evidence_files": len(packed), "credential_scan_passed": True,
        "archive_hashes_verified": True, "cost_bound_cny_including_pilots": cost})
    print(json.dumps({"archive": str(archive), "cost_bound_cny_including_pilots": cost}))


if __name__ == "__main__":
    export(Path(sys.argv[1]), Path(sys.argv[2]))
