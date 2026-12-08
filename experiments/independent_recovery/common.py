"""Shared frozen inputs, neutral target, and fault instrumentation."""

from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import threading

TASKS = {
    "travel": ["reserve", "pay", "confirm"],
    "retail": ["reserve", "charge", "dispatch"],
    "publishing": ["stage", "index", "announce"],
}
CONDITIONS = {
    "normal": [],
    "before_first": ["before_effect:0"],
    "lost_first_receipt": ["after_effect:0"],
    "completed_first_step": ["after_step:0"],
    "lost_second_receipt": ["after_effect:1"],
    "double_crash": ["after_effect:0", "after_effect:1"],
    "revoke_after_first": ["after_step:0"],
}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def plan_for(task):
    plan = []
    for index, action in enumerate(TASKS[task]):
        key = f"{task}:{index}"
        predicates = {"authority": True}
        plan.append({
            "step_id": str(index), "dependencies": [str(index - 1)] if index else [],
            "read_set": list(predicates), "preconditions": predicates,
            "effect": {key: {"task": task, "action": action}},
        })
    return plan


def marker(root, point):
    if os.environ.get("FAULT_POINT") != point:
        return
    with (root / "marker.json").open("w") as handle:
        json.dump({"point": point, "pid": os.getpid()}, handle)
        handle.flush()
        os.fsync(handle.fileno())
    threading.Event().wait()


class Target:
    """Identical transactional receiver contract; no runtime recovery logic."""

    def __init__(self, root, task):
        self.root, self.task = root, task
        self.path = root / "target.sqlite"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS world(resource TEXT PRIMARY KEY,version INTEGER,value TEXT);
                CREATE TABLE IF NOT EXISTS accepted(job TEXT,step TEXT,payload TEXT,receipt TEXT,
                    PRIMARY KEY(job,step));
                CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,operation TEXT,
                    step TEXT,applied INTEGER);
            """)
            db.execute("INSERT OR IGNORE INTO world VALUES ('authority',1,'true')")

    def world(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {key: {"version": version, "value": json.loads(value)}
                    for key, version, value in db.execute("SELECT * FROM world")}

    def receipt(self, job, step):
        with closing(sqlite3.connect(self.path)) as db, db:
            row = db.execute("SELECT payload,receipt FROM accepted WHERE job=? AND step=?",
                             (job, step)).fetchone()
            db.execute("INSERT INTO events(operation,step,applied) VALUES ('query',?,0)", (step,))
            if row:
                return {"job": job, "step": step, "payload": row[0], "receipt": row[1]}

    def commit(self, job, epoch, worker, step, effect, versions, predicates):
        marker(self.root, f"before_effect:{step}")
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT payload,receipt FROM accepted WHERE job=? AND step=?",
                               (job, step)).fetchone()
            if prior:
                status = "REPLAY" if prior[0] == canonical(effect) else "CONFLICT"
                db.execute("INSERT INTO events(operation,step,applied) VALUES (?, ?,0)",
                           (status, step))
                result = {"status": status, "receipt": prior[1]}
            else:
                world = {key: {"version": version, "value": json.loads(value)}
                         for key, version, value in db.execute("SELECT * FROM world")}
                if any(world.get(key, {}).get("version", 0) != value
                       for key, value in versions.items()):
                    return {"status": "STALE_WORLD"}
                if any(world.get(key, {}).get("value") != value for key, value in predicates.items()):
                    return {"status": "INVALID_PREDICATE"}
                # The receiver independently enforces the fixed task contract.
                node = plan_for(self.task)[int(step)]
                predecessor_ok = int(step) == 0 or world.get(
                    f"{self.task}:{int(step) - 1}", {}
                ).get("value") == {"task": self.task, "action": TASKS[self.task][int(step) - 1]}
                if not predecessor_ok or effect != node["effect"] or any(
                    world.get(key, {}).get("value") != value for key, value in node["preconditions"].items()
                ):
                    return {"status": "INVALID_PREDICATE"}
                receipt = hashlib.sha256(canonical([job, step, effect]).encode()).hexdigest()
                for key, value in effect.items():
                    db.execute("""INSERT INTO world VALUES (?,1,?) ON CONFLICT(resource)
                        DO UPDATE SET version=version+1,value=excluded.value""", (key, canonical(value)))
                db.execute("INSERT INTO accepted VALUES (?,?,?,?)", (job, step, canonical(effect), receipt))
                db.execute("INSERT INTO events(operation,step,applied) VALUES ('COMMITTED',?,1)", (step,))
                result = {"status": "COMMITTED", "receipt": receipt}
        if result["status"] in {"COMMITTED", "REPLAY"}:
            marker(self.root, f"after_effect:{step}")
        return result

    def revoke(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE world SET version=version+1,value='false' WHERE resource='authority'")


def versions_for(node, world):
    keys = set(node["read_set"]) | set(node["effect"])
    return {key: world.get(key, {}).get("version", 0) for key in keys}
