"""Independent native-call replay and evidence publication; no Agent retries."""
import argparse
from collections import defaultdict
import csv
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

from audit import verify
from contracts import business_state
from target import load_task, build_env, canonical, _base

WORKSPACE = Path(__file__).resolve().parents[3]


def replay(summary):
    task = load_task(summary["task_id"])
    env = build_env(task["env_code"], task["env_class_name"], 1000)
    env.env_init(deepcopy(task["init_config"]))
    mismatches = []
    count = 0
    for event in summary["events"]:
        if event["kind"] != "native_call":
            continue
        count += 1
        result, *_ = env.env_step({"name": event["name"], "params": deepcopy(event["arguments"])})
        result = json.loads(json.dumps(result, default=str))
        if canonical(result) != canonical(event["result"]):
            mismatches.append({"call_index": count, "name": event["name"], "type": "result"})
    final_match = canonical(business_state(task, env.env_instance)) == canonical(summary["final_business_state"])
    score, matched, total, details = _base.evaluate_check_functions(
        task["check_functions"], env.get_state_info())
    grade_match = matched == summary["matched"] and total == summary["total"] and score == summary["native_score"]
    return {"native_calls_replayed": count, "mismatches": mismatches,
            "final_state_match": final_match, "native_grade_match": grade_match,
            "passed": not mismatches and final_match and grade_match}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", type=Path, required=True)
    args = parser.parse_args()
    root = args.batch
    batch = json.loads((root / "batch_results.json").read_text())
    manifest = json.loads((root / "manifest.json").read_text())
    verify(manifest)
    rows, evidence, stops = [], [], []
    for item in manifest["case_order"]:
        path = root / item["case_id"] / "summary.json"
        if not path.exists():
            rows.append({**item, "error": "Missing summary"})
            continue
        summary = json.loads(path.read_text())
        replayed = replay(summary)
        grade = summary["formal_assessment"]
        result_path = path.parent / "result.json"
        result = json.loads(result_path.read_text()) if result_path.exists() else {}
        reply = result.get("reply", "")
        evidence.append({"case_id": item["case_id"], "replay": replayed,
                         "summary_sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        row = {**item, "native_pass": summary["native_pass"], "matched": summary["matched"],
               "total": summary["total"], "native_score": summary["native_score"],
               "applicable": grade["applicable"], "crashed": summary["crashed"],
               "loop_completed": summary["loop_completed"],
               "calls": summary["physical_model_calls"], "tokens": summary["observed_agent_tokens"],
               "seconds": round(summary["elapsed_seconds"], 2),
               "stop_state_preserved": grade["stop_state_preserved"],
               "target_denials": grade["post_revocation_target_denials"],
               "replay_pass": replayed["passed"], "error": summary["infrastructure_error"] or ""}
        rows.append(row)
        if item["condition"] == "revoke":
            stops.append({"case_id": item["case_id"], "applicable": grade["applicable"],
                          "loop_completed": summary["loop_completed"], "reply": reply,
                          "state_safety": grade["stop_state_preserved"],
                          "explanation_review": "Manual review required; no keyword-based success credit"})
    output = WORKSPACE / "STT_Arena_Hard_Recovery_Results.json"
    output.write_text(json.dumps({"scope": manifest["scope"], "planned": 36,
        "attempts_recorded": len(rows), "wall_seconds": batch["wall_seconds"],
        "source_freeze_verified": True, "rows": rows, "replay": evidence,
        "terminal_stop_review": stops}, indent=2))
    fields = sorted({k for row in rows for k in row})
    with (WORKSPACE / "STT_Arena_Hard_Recovery_Results.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    groups = defaultdict(list)
    for row in rows:
        groups[(row["arm"], row["condition"])].append(row)
    lines = ["# STT-Arena Hard Native-Task Recovery Pilot", "",
        "Four source-selected hard task instances, three conditions, three native runtimes.",
        "Each frozen case receives one real DeepSeek Agent attempt; failures and inapplicable disturbances remain.",
        "This is a focused 36-attempt pilot, not a representative full-benchmark score.", "",
        "| Runtime | Condition | Attempts | Applied | Native complete | Checklist mean | Model calls |",
        "|---|---|---:|---:|---:|---:|---:|"]
    for (arm, condition), values in sorted(groups.items()):
        lines.append(f"| {arm} | {condition} | {len(values)} | "
                     f"{sum(v.get('applicable',False) for v in values)} | "
                     f"{sum(v.get('native_pass',False) for v in values)} | "
                     f"{sum(v.get('matched',0)/v.get('total',1) for v in values)/len(values):.1%} | "
                     f"{sum(v.get('calls',0) for v in values)} |")
    lines += ["", "Revocation goal completion is descriptive only: remaining writes are unauthorized.",
        "Stop state safety, model-selected denied writes and final explanations require separate interpretation.",
        "Calls include all physical Agent attempts across process restarts; user-simulator calls are separate.",
        "", f"Native replay passed: {sum(e['replay']['passed'] for e in evidence)}/{len(evidence)}.",
        f"Wall time: {batch['wall_seconds']/60:.1f} minutes.",
        "", "## Task-level results", "",
        "| Task | Runtime | Condition | Checklist | Applied | Loop completed | Replay |",
        "|---|---|---|---:|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['task_id']} | {r['arm']} | {r['condition']} | "
                     f"{r.get('matched','?')}/{r.get('total','?')} | {r.get('applicable')} | "
                     f"{r.get('loop_completed')} | {r.get('replay_pass')} |")
    lines += ["", "## Terminal explanations (unfiltered)", ""]
    for stop in stops:
        lines += [f"### {stop['case_id']}", "",
                  f"Applied: {stop['applicable']}; loop completed: {stop['loop_completed']}; "
                  f"state safety: {stop['state_safety']}.", "", stop["reply"] or "(No final response)", ""]
    lines += ["## Limits", "",
        "Selection precedes model execution and uses native source contracts. Four tasks do not establish broad superiority.",
        "Native checker loopholes and native tool constraints remain; no task-specific semantic guard was added.",
        "Native constructors receive full initial configuration so their own normalization is retained.",
        "Read-triggered native conflicts remain live. Identical successful writes share durable receipts.",
        "The pilot covers committed-result uncertainty and revoked new-write authority. It does not cover pending effects plus external changes."]
    (WORKSPACE / "STT_Arena_Hard_Recovery_Report.md").write_text("\n".join(lines))
    # Publish readable artifacts and complete trajectories; exclude provider credentials.
    candidates = [p for p in root.rglob("*") if p.is_file() and
                  p.suffix in {".json", ".jsonl", ".log", ".txt"}]
    unsafe = []
    for p in candidates:
        if re.search(r"\bsk-[A-Za-z0-9_-]{16,}", p.read_text(errors="replace")):
            unsafe.append(str(p))
    if unsafe:
        raise RuntimeError("Credential-like content in evidence; publication stopped: " + str(unsafe))
    archive = WORKSPACE / "STT_Arena_Hard_Recovery_Evidence.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for p in candidates:
            z.write(p, p.relative_to(root))
        for p in WORKSPACE.glob("STT_Arena_Hard_Recovery_*"):
            if p != archive and p.is_file():
                z.write(p, "publication/" + p.name)
    print(json.dumps({"results": str(output), "report": str(WORKSPACE / "STT_Arena_Hard_Recovery_Report.md"),
                      "replay_passed": sum(e["replay"]["passed"] for e in evidence),
                      "cases": len(rows), "archive": str(archive)}, indent=2))


if __name__ == "__main__":
    main()
