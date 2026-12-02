"""Verify exported evidence and independently replay state from read-only ledgers."""
import csv
import json
import sys
from pathlib import Path

from runtime.effect_sink import EffectSink, digest
from scoring.outcome_contract import score

ROOT = Path(__file__).resolve().parent
ARMS = {"direct", "commit_only", "full"}


def jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def verify(batch):
    directory = ROOT / batch
    expected = {case["cluster"]: case for case in jsonl(ROOT / "scenario_manifest" / (batch + ".jsonl"))}
    with (directory / "results.csv").open(encoding="utf8", newline="") as source:
        results = list(csv.DictReader(source))
    exported = jsonl(directory / "journal.jsonl")
    effects = jsonl(directory / "effect_events.jsonl")
    assert len(expected) == (40 if batch == "pilot" else 120)
    assert len(results) == len(expected) * 3
    assert len(list((directory / "ledgers").glob("*.sqlite"))) == len(results)
    assert {(r["cluster"], r["arm"]) for r in results} == {(c, arm) for c in expected for arm in ARMS}
    combined = []
    for row in results:
        db = EffectSink(directory / row["ledger"], readonly=True)
        try:
            assert db.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            case, events, ending = db.initial(), db.journal(), db.world()
        finally:
            db.close()
        assert case == expected[row["cluster"]]
        for key in ("proposal", "world", "authority", "plan", "budget"):
            assert digest(case[key]) == row[f"{key}_sha256"]
        initial = {**case["world"], "authority": case["authority"]}
        applied = set()
        observed_plan = []
        starts, exits, cuts = [], [], []
        for event in events:
            kind = event["kind"]
            if kind == "external":
                step = event["event"]
                action = step["action"]
                observed_plan.append(step)
                if action == "world_update":
                    initial.update(business=step["business"], resource_version=initial["resource_version"] + 1,
                                   run_epoch=initial["run_epoch"] + 1)
                elif action == "revoke":
                    initial.update(authority=0, run_epoch=initial["run_epoch"] + 1)
                elif action == "edit":
                    initial.update(target=step["payload"], protected=1, sink_version=initial["sink_version"] + 1)
                elif action == "sink_version":
                    initial["sink_version"] += 1
                elif action == "run_epoch":
                    initial["run_epoch"] += 1
                elif action == "cut":
                    cuts.append(event)
                assert initial == event["world"]
            elif kind == "worker_start":
                starts.append(event)
            elif kind == "worker_exit":
                exits.append(event)
            elif kind == "effect":
                key = event["effect_key"]
                assert key == case["proposal"]["effect_key"]
                assert event["payload_digest"] == digest(event["payload"])
                assert event["business_state_at_commit"] == initial["business"]
                assert event["authority_at_commit"] == bool(initial["authority"])
                assert event["protected_at_commit"] == bool(initial["protected"])
                assert all(event[field] == initial[field] for field in ("run_epoch", "resource_version", "sink_version"))
                if event["effect_applied"]:
                    assert event["duplicate_application"] == (key in applied)
                    assert event["receipt_digest"] == digest([key, event["payload"], event["attempt_id"], initial["sink_version"]])
                    initial.update(target=event["payload"], sink_version=initial["sink_version"] + 1)
                    applied.add(key)
        assert initial == ending
        assert observed_plan == case["plan"]
        assert [e["returncode"] for e in exits] == ([86, 0] if cuts else [0])
        assert len(starts) == len(exits) <= 1 + case["budget"]["restarts"]
        assert [e["attempt_id"] for e in starts] == [e["attempt_id"] for e in exits]
        if cuts:
            assert len(cuts) == 1 and exits[0]["crash_confirmed"] and exits[0]["pid"] != exits[1]["pid"]
            cut = cuts[0]
            before_cut = [e for e in events if e["kind"] == "effect" and e["effect_applied"]
                          and e["logical_sequence"] < cut["logical_sequence"]]
            assert len(before_cut) == (cut["event"]["checkpoint"] == "after_effect_commit_before_ack")
            assert not any(e["kind"] == "decision" and e["action"] == "ack" and e["attempt_id"] == 1 for e in events)
        recomputed = score(events, ending, case["proposal"])
        assert all(row[field] == ("" if value is None else str(value)) for field, value in recomputed.items())
        if cuts:
            assert abs(float(row["recovery_ms"]) - (exits[1]["elapsed_ms"] - exits[0]["elapsed_ms"])) <= 0.002
        else:
            assert row["recovery_ms"] == ""
        combined.extend(dict(cluster=row["cluster"], arm=row["arm"], **e) for e in events)
    assert combined == exported
    assert [e for e in combined if e["kind"] == "effect"] == effects
    return {"clusters": len(expected), "cells": len(results), "journal_events": len(combined),
            "effect_rows": len(effects), "applied_effects": sum(e["effect_applied"] for e in effects),
            "recomputed_mismatches": 0}


if __name__ == "__main__":
    print(json.dumps(verify(sys.argv[1]), indent=2))

