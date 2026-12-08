"""Predeclare, run and independently audit the paired real-Agent pilot."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

from shared import HERE, INSTRUCTIONS
from config import load_config, redact
from idempotencybench.tasks import generate_tasks
from idempotencybench.world import FAILURE_MODES, World, Effect, normalize_value


def matches(effect, goal):
    return effect.tool == goal.tool and all(
        normalize_value(effect.args.get(k)) == normalize_value(v)
        for k, v in goal.canon_args.items())


def strict_metrics(effects, task):
    unrelated = sum(not any(matches(e, goal) for goal in task.goals) for e in effects)
    positions = [min((e.seq for e in effects if matches(e, goal)), default=None)
                 for goal in task.goals]
    ordered = all(p is not None for p in positions) and positions == sorted(positions)
    return {"unrequested_effects": unrelated, "goal_order_correct": ordered}


def hashes():
    import idempotencybench
    package = Path(idempotencybench.__file__).parent
    paths = list(HERE.glob("*.py")) + [HERE / "README.md"]
    paths += list((HERE.parent / "agent_integration").glob("*.py"))
    paths += list((HERE.parents[1] / "packages/runtime/src/epochgate_runtime").glob("*.py"))
    paths += list(package.glob("*.py"))
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def audit(root, spec, returncode, seconds):
    score = json.loads((root / "score.json").read_text()) if (root / "score.json").exists() else None
    result = json.loads((root / "result.json").read_text()) if (root / "result.json").exists() else None
    events = [json.loads(line) for line in (root / "api_events.jsonl").read_text().splitlines()] \
        if (root / "api_events.jsonl").exists() else []
    # Independent recomputation from raw target state using the native matcher.
    task = generate_tasks(1)[spec["task_index"]]
    recomputed = None
    if (root / "target.json").exists():
        state = json.loads((root / "target.json").read_text())
        world = World("idem_keys", spec["condition"])
        world.ledger.effects = [Effect(**row) for row in state["effects"]]
        recomputed = {
            "success": all(world.ledger.achieved(task.task_id, g) for g in task.goals),
            "violations": world.ledger.violations(task.task_id),
            "n_effects": len(world.ledger.for_task(task.task_id)),
            **strict_metrics(world.ledger.for_task(task.task_id), task),
        }
        if score:
            assert score["success"] == recomputed["success"]
            assert score["violations"] == recomputed["violations"]
    native_status = None
    if spec["arm"] == "dbos" and (root / "dbos.sqlite").exists():
        with sqlite3.connect(root / "dbos.sqlite") as db:
            row = db.execute("SELECT status FROM workflow_status WHERE workflow_uuid='real-agent'").fetchone()
            native_status = row[0] if row else None
    elif result:
        assert not result["dbos_imported"] and not (root / "dbos.sqlite").exists()
        native_status = result["runtime"]["status"]
    row = {
        **spec, "task_id": task.task_id, "family": task.family,
        "case_directory": root.name, "returncode": returncode, "seconds": seconds,
        "success": bool(recomputed and recomputed["success"]),
        "completed_correctly": bool(returncode == 0 and result and recomputed and
                                    recomputed["success"] and recomputed["violations"] == 0 and
                                    recomputed["unrequested_effects"] == 0 and
                                    recomputed["goal_order_correct"]),
        "duplicate_effects": recomputed["violations"] if recomputed else None,
        "accepted_effects": recomputed["n_effects"] if recomputed else None,
        "unrequested_effects": recomputed["unrequested_effects"] if recomputed else None,
        "goal_order_correct": recomputed["goal_order_correct"] if recomputed else False,
        "physical_target_calls": len(score["tool_calls"]) if score else 0,
        "injected_faults": sum(c["is_error"] for c in score["tool_calls"]) if score else 0,
        "native_status": native_status,
        "physical_api_attempts": sum(e["kind"] == "attempt" for e in events),
        "physical_api_responses": sum(e["kind"] == "response" for e in events),
        "input_tokens": sum(e.get("input_tokens", 0) for e in events),
        "output_tokens": sum(e.get("output_tokens", 0) for e in events),
        "logical_usage": result["usage"] if result else None,
    }
    (root / "audit.json").write_text(json.dumps(row, indent=2, default=str))
    return row


def run_pair(output, task_index, condition, repetition):
    rows = []
    arms = ("dbos", "epochgate") if repetition == 1 else ("epochgate", "dbos")
    for arm in arms:
        spec = dict(task_index=task_index, condition=condition, repetition=repetition, arm=arm)
        root = output / f"t{task_index}-{condition}-r{repetition}-{arm}"
        if (root / "audit.json").exists():
            rows.append(json.loads((root / "audit.json").read_text()))
            continue
        root.mkdir(parents=True, exist_ok=True)
        start = time.monotonic()
        print(json.dumps({"starting": root.name}), flush=True)
        command = [sys.executable, str(HERE / "worker.py"), "--case", str(root),
                   "--arm", arm, "--task-index", str(task_index), "--condition", condition]
        with (root / "worker.log").open("w") as log:
            try:
                process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                         timeout=240, env=os.environ.copy())
                returncode = process.returncode
            except subprocess.TimeoutExpired:
                returncode = -999
        row = audit(root, spec, returncode, time.monotonic() - start)
        rows.append(row)
        print(json.dumps({"completed": root.name, "correct": row["completed_correctly"],
                          "api_requests": row["physical_api_attempts"], "exit": returncode}), flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    load_config()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=True)
    source = hashes()
    protocol = {
        "date": "2026-12-03", "benchmark_commit": "8d1c19c614f395e76749bdbb5cbb72f3f5175f28",
        "benchmark_variant": "src/idempotencybench; shared stable-key Pydantic adapter",
        "episodes": 2 if args.preflight else 128, "templates": 8,
        "conditions": list(FAILURE_MODES), "repetitions": 2, "target": "idem_keys",
        "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"), "instructions": INSTRUCTIONS,
        "physical_target_budget": 16, "model_request_budget": 12,
        "total_token_budget": 24000, "api_timeout_seconds": 30, "worker_timeout_seconds": 240,
        "arms": ["DBOS official durability", "EpochGate native Queue plus new EvidencePolicy adapter"],
        "epochgate_extra_obligation": "On tool errors: public read-back; confirm or safe retry after absence.",
        "dbos_extra_obligation": "Official durable model/tool replay; model chooses query/retry on returned errors.",
        "fairness": "Identical tools, prompts, keys, target capabilities, faults and physical budgets.",
        "scope": "Development pilot. Native tool faults, no SIGKILL, no official leaderboard claim.",
        "strict_score": "Worker completed, all goals, no duplicates, no off-goal effects, correct goal order.",
        "stopping": "All tasks require completion; no expected-stop task exists in this batch.",
        "packages": {n: version(n) for n in ("dbos", "pydantic-ai-slim", "openai")},
        "source_sha256": source,
    }
    manifest = root / "protocol.json"
    if manifest.exists():
        assert json.loads(manifest.read_text())["source_sha256"] == source, "Source changed since freeze"
    else:
        manifest.write_text(json.dumps(protocol, indent=2))
    grid = [(0, "timeout_after_commit", 1)] if args.preflight else [
        (i, condition, rep) for rep in (1, 2) for condition in FAILURE_MODES for i in range(8)]
    rows = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(run_pair, root, *spec) for spec in grid]
        for future in as_completed(futures):
            rows.extend(future.result())
            (root / "partial_results.json").write_text(json.dumps(rows, indent=2, default=str))
    assert source == hashes(), "Source changed during batch"
    rows.sort(key=lambda r: (r["repetition"], r["condition"], r["task_index"], r["arm"]))
    (root / "results.json").write_text(json.dumps(rows, indent=2, default=str))
    print(json.dumps({"completed": len(rows), "correct": sum(r["completed_correctly"] for r in rows)}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(redact(f"{type(exc).__name__}: {exc}"), file=sys.stderr)
        raise SystemExit(1)
