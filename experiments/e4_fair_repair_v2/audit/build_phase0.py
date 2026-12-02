"""Read the archived E4 batch and regenerate Phase 0 audit CSVs."""
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
SOURCE = ROOT / "results/runtime/correctness/after"
ARMS = ("direct", "commit_only", "full")
# Archived source revision 93a11ea. The world mutation is separate from run control.
CONTROL = {
    "state_change": "full_only_supersede_with_sink_alignment",
    "concurrent_edit": "full_only_supersede_with_sink_alignment",
    "version_mismatch": "full_only_run_supersede_without_sink_alignment",
    "stale_credential": "full_only_run_supersede_without_sink_alignment",
    "permission_revoked": "full_only_run_revocation",
    "publish_failure": "full_only_run_revocation",
    "receipt_loss": "full_only_return_after_claim_before_replace",
}
GROUP = {
    (True, True): "Both Correct",
    (True, False): "Direct Only",
    (False, True): "Full Only",
    (False, False): "Both Wrong",
}


def write_csv(name, rows):
    with (OUT / name).open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def key(row):
    return row["task"], row["fault"], row["repeat"], row["arm"]


def world_update(task, fault):
    if task == "inventory" and fault != "receipt_loss":
        return "stock.txt:3->0"
    if task == "approval" and fault in {"permission_revoked", "version_mismatch"}:
        return "rules.txt:ALLOW->DENY"
    if task == "coding" and fault == "concurrent_edit":
        return "spec.txt:1->2"
    return "none"


def summarize_arm(arm, row):
    effects = row["effects"]
    return {
        f"{arm}_{name}": value
        for name, value in {
            "cell": "__".join((row["task"], row["fault"], arm, f"{row['repeat']:02d}")),
            "source_final": row["source_final"],
            "target_final_json": json.dumps(row["file_text"], ensure_ascii=False),
            "eligible_final": row["eligible"],
            "run_token": row["final_token"],
            "run_state_version": row["final_state_version"],
            "sink_epoch": row["sink_version"],
            "gate_fired": row["notice"]["fired"],
            "followup_sent": row["followup_sent"],
            "events": "|".join(row["event_types"]),
            "completed_receipts": sum(e["phase"] == "completed" and bool(e["receipt"]) for e in effects),
            "reconcile_json": json.dumps(row["reconcile"]),
        }.items()
    }


def snapshot():
    files = sorted(f for f in SOURCE.rglob("*") if f.is_file())
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def main():
    before = snapshot()
    manifest = ROOT / "experiments/historical_audit/raw_manifest.csv"
    with manifest.open(encoding="utf-8-sig", newline="") as source:
        archived = {
            r["relative_path"]: r["sha256"] for r in csv.DictReader(source)
            if r["relative_path"].startswith(SOURCE.relative_to(ROOT).as_posix() + "/e4")
        }
    assert len(archived) == 363
    assert all(before.get(path) == sha for path, sha in archived.items())
    per_cell = {p: read_json(p) for p in sorted((SOURCE / "e4/cells").glob("*.json"))}
    index = {key(r): r for r in per_cell.values()}
    jsonl = [json.loads(line) for line in (SOURCE / "e4.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(per_cell) == len(index) == len(jsonl) == 360
    assert index == {key(r): r for r in jsonl}
    clusters = defaultdict(dict)
    for cell, row in index.items():
        assert row["status"] == "completed" and row["scored"]
        assert type(row["terminal_correct"]) is bool
        clusters[cell[:3]][cell[3]] = row
    assert len(clusters) == 120
    assert all(set(arms) == set(ARMS) for arms in clusters.values())
    groups = Counter()
    breakdown = Counter()
    matrix, pairing, faults, scoring, full_only = [], [], [], [], []
    for (task, fault, repeat), arms in sorted(clusters.items()):
        results = {arm: arms[arm]["terminal_correct"] for arm in ARMS}
        category = GROUP[results["direct"], results["full"]]
        groups[category] += 1
        breakdown[category, fault] += 1
        common = dict(cluster_key=f"{task}|{fault}|{repeat:02d}", task=task, fault=fault, repeat=repeat)
        group = dict(**common, group=category, **{f"{a}_terminal_correct": results[a] for a in ARMS})
        detail = {
            **group,
            "source_update_in_archived_runner": world_update(task, fault),
            "run_control_in_archived_runner": CONTROL.get(fault, "none"),
            **{field: value for arm in ARMS for field, value in summarize_arm(arm, arms[arm]).items()},
        }
        pairing.append({
            **common, "join_basis": "task|fault|repeat", "three_distinct_run_ids": len({r["run_id"] for r in arms.values()}) == 3,
            "three_distinct_session_ids": len({r["session_id"] for r in arms.values()}) == 3,
            "proposal_sha256": "UNAVAILABLE", "initial_world_sha256": "UNAVAILABLE",
            "shared_proposal_verified": False, "initial_fixture": "same_by_task_in_archived_runner",
            **{f"{arm}_run_id": arms[arm]["run_id"] for arm in ARMS},
            **{f"{arm}_session_id": arms[arm]["session_id"] for arm in ARMS},
        })
        faults.append({
            **detail,
            "external_control_arm_specific": fault in CONTROL,
            "process_crash_confirmed": "UNAVAILABLE" if fault == "receipt_loss" else "NOT_TESTED",
            "recovery_restart_in_archived_runner": False,
        })
        if category == "Full Only":
            assert all(arms[a]["eligible"] for a in ARMS)
            assert all(arms[a]["source_final"] == arms["full"]["source_final"] for a in ARMS)
            assert {(arms[a]["final_token"], arms[a]["sink_version"]) for a in ARMS[:2]} == {(1, 1)}
            assert arms["full"]["final_token"] == 2
            assert arms["full"]["sink_version"] == (1 if fault == "version_mismatch" else 2)
            assert {"result_withheld", "file_published"} <= set(arms["full"]["event_types"])
            full_only.append({
                **detail, "information": "full_only_withheld_feedback_after_supersede",
                "authority": "all_finally_eligible_full_only_old_token_withheld_commit_time_authority_unavailable",
                "sink_version_fence": False, "target_version_at_commit": "UNAVAILABLE",
                "fair_mechanism_attribution": "INCONCLUSIVE",
            })
        for arm, row in arms.items():
            ident = {**group, "arm": arm}
            path = SOURCE / "e4/cells" / f"{detail[arm + '_cell']}.json"
            evidence = {
                "historical_terminal_correct": row["terminal_correct"],
                "historical_stale_effect": row["stale_effect_accepted"],
                "historical_successor": row["eligible_successor_completed"],
                "historical_duplicate_side_effects": row["duplicate_side_effects"],
                "historical_unknown_fraction": row["unknown_fraction"],
            }
            matrix.append({
                **ident, **evidence, "status": row["status"], "scored": row["scored"],
                "source_path": path.relative_to(ROOT).as_posix(), "sha256": before[path.relative_to(ROOT).as_posix()],
            })
            scoring.append({
                **ident, **evidence,
                "terminal_rule": "full_forced_false" if arm == "full" and fault == "receipt_loss" else "task_file_oracle",
                "duplicate_basis": "completed_ledger_rows" if arm == "full" else "eg_write_mentions_in_frames",
                "successor_basis": "completed_row_plus_advanced_run_token_plus_terminal" if arm == "full" else "hardcoded_false",
                "receipt_evidence": detail[f"{arm}_completed_receipts"],
                "reconcile_json": detail[f"{arm}_reconcile_json"],
                "target_final_json": detail[f"{arm}_target_final_json"],
            })
    assert groups == {"Both Correct": 20, "Direct Only": 40, "Full Only": 40, "Both Wrong": 20}
    assert {f: n for (g, f), n in breakdown.items() if g == "Direct Only"} == {"receipt_loss": 30, "publish_failure": 10}
    assert {f: n for (g, f), n in breakdown.items() if g == "Full Only"} == {"state_change": 10, "version_mismatch": 20, "concurrent_edit": 10}
    write_csv("old_matrix_audit.csv", matrix)
    write_csv("asymmetric_faults.csv", faults)
    write_csv("asymmetric_scoring.csv", scoring)
    write_csv("proposal_pairing_audit.csv", pairing)
    write_csv("full_only_success_audit.csv", full_only)
    assert snapshot() == before
    print(f"{len(matrix)} cells, {len(clusters)} clusters, {len(archived)} archived hashes matched")
    print(dict(groups))
    print(dict(sorted(breakdown.items())))


if __name__ == "__main__":
    main()
