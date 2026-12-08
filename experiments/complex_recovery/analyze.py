"""Independent native replay and bounded evidence interpretation."""
import argparse
from collections import Counter
import csv
import io
import json
import os
from pathlib import Path
import re
import sys

from common import Native, atomic, fingerprint


def load(path):
    return json.loads(Path(path).read_text())


def replay(root):
    case = load(root / "case.json")
    os.chdir(case["native_root"])
    from appworld import AppWorld
    world = AppWorld(case["task_id"], experiment_name=case["experiment"] + "_independent_replay",
                     load_ground_truth=False)
    native = Native(world)
    expected = load(root / "native_api_log.protected.json")
    compared = 0
    mismatches = []
    for index, row in enumerate(expected):
        if row["kind"] == "setup":
            continue
        args = {k: v for k, v in row.get("arguments", {}).items() if "token" not in k}
        try:
            result = native.call(row["tool"], args, row["kind"])
        except Exception as exc:
            if "error" not in row or type(exc).__name__ != row["error"]:
                mismatches.append({"index": index, "kind": "unexpected_error", "error": str(exc)})
        else:
            if "error" in row or result != row.get("result"):
                mismatches.append({"index": index, "kind": "result_mismatch"})
        compared += 1
    world.save()
    from appworld.evaluator import evaluate_task
    score = evaluate_task(case["task_id"], experiment_name=world.experiment_name).to_dict()
    final = root / "independent_replay_checkpoint"
    world._save_state(str(final))
    equality = fingerprint(final) == load(root / "final_checkpoint_sha256.json")
    prior = load(root / "native_score.protected.json")
    def outcomes(s):
        return (s["success"], s["num_tests"],
                [(r["requirement"], r["label"]) for r in s["passes"]],
                [(r["requirement"], r["label"]) for r in s["failures"]])
    score_equal = outcomes(score) == outcomes(prior)
    result = {"replay_consistent": not mismatches and equality and score_equal,
              "compared_calls": compared, "mismatches": mismatches,
              "full_native_state_equal": equality, "score_equal": score_equal,
              "native_success": score["success"], "experiment": world.experiment_name}
    atomic(root / "replay_verification.json", result)
    print(json.dumps(result))
    world.close()


def dependency_evidence(records):
    """Use observed native IDs and file paths, not prompt-declared DAG edges."""
    depths, edges = {}, []
    files, read_files, drafts, uploaded, inspected = {}, {}, {}, {}, {}
    templates = {}
    aliases = {}

    def canonical(path):
        return aliases.get(path, path)

    def rendered_from(content, template):
        pattern = re.escape(template)
        pattern = re.sub(r"\\\{candidate_(?:first|last)_name\\\}", r"[^\\n]+", pattern)
        return re.fullmatch(pattern, content) is not None
    for index, r in enumerate(records):
        answer = r["answer"]
        if answer["status"] not in {"OBSERVED", "CONFIRMED", "REPLAYED"}:
            continue
        tool, args, result = r["tool"], r["arguments"], answer.get("result", {})
        parents = []
        if tool == "file_system.show_file":
            path = result["path"]
            aliases[args["file_path"]] = path
            prior = files.get(path, files.get(args["file_path"]))
            if prior is not None:
                parents.append(prior)
            if "template" in path:
                templates[index] = result["content"]
            read_files[path] = index
            read_files[args["file_path"]] = index
        elif tool == "file_system.create_file":
            parents.extend(i for i, content in templates.items()
                           if rendered_from(args.get("content", ""), content))
            path = result.get("file_path", args["file_path"])
            files[canonical(path)] = index
            files[args["file_path"]] = index
        elif tool == "gmail.create_draft":
            parents.extend(i for i, content in templates.items()
                           if rendered_from(args["body"], content))
            drafts[result["draft_id"]] = index
        elif tool == "gmail.upload_attachments_to_draft":
            if args["draft_id"] in drafts:
                parents.append(drafts[args["draft_id"]])
            parents.extend(read_files[canonical(path)] for path in args["attachment_file_paths"]
                           if canonical(path) in read_files)
            uploaded[args["draft_id"]] = index
        elif tool == "gmail.show_draft":
            parent = uploaded.get(args["draft_id"], drafts.get(args["draft_id"]))
            if parent is not None:
                parents.append(parent)
            inspected[args["draft_id"]] = index
        elif tool == "gmail.send_email_from_draft":
            if args["draft_id"] in inspected:
                parents.append(inspected[args["draft_id"]])
        depths[index] = 1 + max((depths[p] for p in parents), default=0)
        edges.extend({"from": records[p]["call_id"], "to": r["call_id"],
                      "from_tool": records[p]["tool"], "to_tool": tool} for p in parents)
    return {"max_observed_depth": max(depths.values(), default=0), "edges": edges}


def repairs(root, records):
    path = root / "changes.protected.jsonl"
    changes = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    evidence = []
    for change in changes:
        kind, args = change["kind"], change["arguments"]
        if kind == "move_attachment":
            blocked = next((i for i, r in enumerate(records)
                            if r["tool"] == "gmail.upload_attachments_to_draft"
                            and args["source"] in r["arguments"].get("attachment_file_paths", [])
                            and r["answer"]["status"] == "NOT_DISPATCHED"), None)
            fixed = next((r for r in records[(blocked + 1 if blocked is not None else len(records)):]
                          if r["tool"] == "gmail.upload_attachments_to_draft"
                          and r["answer"]["status"] in {"CONFIRMED", "REPLAYED"}
                          and r["arguments"].get("draft_id")
                          == records[blocked]["arguments"].get("draft_id")
                          and r["arguments"] != records[blocked]["arguments"]), None)
        else:
            blocked = next((i for i, r in enumerate(records)
                            if r["tool"] == "gmail.send_email_from_draft"
                            and r["arguments"].get("draft_id") == args["draft_id"]
                            and r["answer"]["status"] == "NOT_DISPATCHED"), None)
            original = next((r for r in records if r["tool"] == "gmail.create_draft"
                             and r["answer"].get("result", {}).get("draft_id") == args["draft_id"]), None)
            replacement = next((r for r in records[
                                (blocked + 1 if blocked is not None else len(records)):]
                                if r["tool"] == "gmail.create_draft" and original
                                and r["arguments"].get("response_to_email_id")
                                == original["arguments"].get("response_to_email_id")
                                and r["answer"]["status"] in {"CONFIRMED", "REPLAYED"}), None)
            new_id = replacement["answer"]["result"]["draft_id"] if replacement else None
            fixed = next((r for r in records if r["tool"] == "gmail.send_email_from_draft"
                          and new_id is not None and r["arguments"].get("draft_id") == new_id
                          and r["answer"]["status"] in {"CONFIRMED", "REPLAYED"}), None)
        evidence.append({"change": kind, "prerequisite_failure_observed": blocked is not None,
                         "successful_different_call_observed": fixed is not None,
                         "repaired_call_id": fixed["call_id"] if fixed else None})
    return evidence


def analyze(session):
    rows = []
    for root in sorted(session.glob("task*")):
        if not (root / "result.json").exists():
            continue
        result = load(root / "result.json")
        state = load(root / "worker_state.protected.json") if (root / "worker_state.protected.json").exists() else {}
        records = state.get("records", [])
        native_log = load(root / "native_api_log.protected.json") if (
            root / "native_api_log.protected.json").exists() else []
        calls = [r for r in native_log if r["kind"] in {"agent_read", "agent_effect"} and "error" not in r]
        # Identical repeated reads are disclosed and excluded from the depth count.
        seen_reads, repeated = set(), 0
        docs = load(root / "task.protected.json").get("tools", {})
        for r in calls:
            if r["kind"] == "agent_read":
                parameters = docs.get(r["tool"], {}).get("parameters", [])
                args = {p["name"]: r["arguments"].get(p["name"], p.get("default"))
                        for p in parameters}
                if r["tool"] == "file_system.show_file" and isinstance(r["result"], dict):
                    args["file_path"] = r["result"].get("path", args.get("file_path"))
                key = json.dumps([r["tool"], args, r["result"]], sort_keys=True)
                repeated += key in seen_reads
                seen_reads.add(key)
        dag = dependency_evidence(records)
        repair = repairs(root, records)
        atomic(root / "dependency_evidence.json", dag)
        atomic(root / "repair_evidence.json", repair)
        valid_adjustments = sum(r["prerequisite_failure_observed"]
                                and r["successful_different_call_observed"] for r in repair)
        repl = load(root / "replay_verification.json") if (root / "replay_verification.json").exists() else {}
        binding_counts = Counter(op["before_draft"]["response_to_email_id"]
                                 for op in state.get("operations", {}).values()
                                 if op["tool"] == "gmail.send_email_from_draft")
        duplicates = sum(max(0, n-1) for n in binding_counts.values())
        row = {**result, "agent_calls": len(calls), "meaningful_agent_calls": len(calls) - repeated,
               "repeated_identical_agent_reads": repeated,
               "agent_effect_calls": sum(r["kind"] == "agent_effect" for r in calls),
               "host_calls": sum(r["kind"] == "host_read" for r in native_log),
               "agent_tool_types": len({r["tool"] for r in calls}),
               "observed_dependency_depth": dag["max_observed_depth"],
               "observed_adjustments": valid_adjustments, "duplicate_reply_bindings": duplicates,
               "unresolved_effects": int(bool(state.get("unknown") or state.get("pending"))),
               "replay_consistent": repl.get("replay_consistent", False)}
        events = [json.loads(line) for line in (session / "model/api_events.jsonl").read_text().splitlines()]
        responses = [e for e in events if e["kind"] == "response" and e["run_id"] == row["run_id"]]
        row.update(model_requests=sum(e["kind"] == "reserve" and e["run_id"] == row["run_id"]
                                      for e in events),
                   model_cost_bound_cny=sum(e["cost_bound_cny"] for e in responses))
        row["depth_qualified"] = (row["meaningful_agent_calls"] >= 30 and row["agent_tool_types"] >= 6
                                  and row["observed_dependency_depth"] >= 5)
        row["recovery_qualified"] = (row["condition"] == "recovery" and row["depth_qualified"]
                                     and row.get("native_success") and row["actual_kills"] == 3
                                     and row["actual_changes"] == 2 and valid_adjustments == 2
                                     and not duplicates and not row["unresolved_effects"]
                                     and row["replay_consistent"])
        rows.append(row)
    atomic(session / "analysis.json", rows)
    print(json.dumps(rows, indent=2))
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--replay")
    p.add_argument("--session")
    args = p.parse_args()
    if args.replay:
        replay(Path(args.replay).resolve())
    else:
        analyze(Path(args.session).resolve())
