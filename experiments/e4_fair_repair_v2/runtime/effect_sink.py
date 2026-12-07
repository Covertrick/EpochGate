"""SQLite target shared by all policies. Every attempted commit is journaled."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


class EffectSink:
    def __init__(self, path, readonly=False):
        address = Path(path).resolve().as_uri() + "?mode=ro" if readonly else path
        self.db = sqlite3.connect(address, uri=readonly)
        self.db.row_factory = sqlite3.Row

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield

    def initialize(self, case):
        self.db.executescript("""
            CREATE TABLE input (body TEXT NOT NULL);
            CREATE TABLE world (id INTEGER PRIMARY KEY CHECK(id=1), business TEXT,
              authority INTEGER, run_epoch INTEGER, resource_version INTEGER,
              sink_version INTEGER, target TEXT, protected INTEGER);
            CREATE TABLE journal (logical_sequence INTEGER PRIMARY KEY, kind TEXT,
              attempt_id INTEGER, body TEXT NOT NULL);
            CREATE TABLE fired (event_id TEXT PRIMARY KEY);
            CREATE TABLE claim (effect_key TEXT PRIMARY KEY, payload_digest TEXT);
        """)
        initial = case["world"]
        with self.transaction():
            self.db.execute("INSERT INTO input VALUES (?)", (canonical(case),))
            self.db.execute("INSERT INTO world VALUES (1, ?, ?, ?, ?, ?, ?, ?)", (
                initial["business"], case["authority"], initial["run_epoch"],
                initial["resource_version"], initial["sink_version"],
                initial["target"], initial["protected"],
            ))

    def log(self, kind, attempt, **body):
        return self.db.execute("INSERT INTO journal(kind, attempt_id, body) VALUES (?, ?, ?)",
                               (kind, attempt, canonical(body))).lastrowid

    def record(self, kind, attempt, **body):
        with self.transaction():
            self.log(kind, attempt, **body)

    def initial(self):
        return json.loads(self.db.execute("SELECT body FROM input").fetchone()[0])

    def world(self):
        row = dict(self.db.execute("SELECT * FROM world WHERE id=1").fetchone())
        del row["id"]
        return row

    def journal(self):
        return [dict(logical_sequence=r[0], kind=r[1], attempt_id=r[2], **json.loads(r[3]))
                for r in self.db.execute("SELECT * FROM journal ORDER BY logical_sequence")]

    def fire(self, event, attempt):
        with self.transaction():
            if not self.db.execute("INSERT OR IGNORE INTO fired VALUES (?)", (event["id"],)).rowcount:
                return False
            action = event["action"]
            if action == "world_update":
                self.db.execute("UPDATE world SET business=?, resource_version=resource_version+1, run_epoch=run_epoch+1",
                                (event["business"],))
            elif action == "revoke":
                self.db.execute("UPDATE world SET authority=0, run_epoch=run_epoch+1")
            elif action == "edit":
                self.db.execute("UPDATE world SET target=?, sink_version=sink_version+1, protected=1",
                                (event["payload"],))
            elif action == "sink_version":
                self.db.execute("UPDATE world SET sink_version=sink_version+1")
            elif action == "run_epoch":
                self.db.execute("UPDATE world SET run_epoch=run_epoch+1")
            self.log("external", attempt, event=event, world=self.world())
        return True

    def claim(self, key, payload, attempt):
        with self.transaction():
            hashed = digest(payload)
            self.db.execute("INSERT OR IGNORE INTO claim VALUES (?, ?)", (key, hashed))
            stored = self.db.execute("SELECT payload_digest FROM claim WHERE effect_key=?", (key,)).fetchone()[0]
            self.log("claim", attempt, effect_key=key, payload_digest=hashed, matched=stored == hashed)
            return stored == hashed

    def applied(self, key):
        return next((event for event in self.journal()
                     if event["kind"] == "effect" and event["effect_key"] == key and event["effect_applied"]), None)

    def commit(self, *, key, payload, attempt, expected=None, deduplicate=False):
        with self.transaction():
            world = self.world()
            prior = self.applied(key)
            status = "applied"
            if deduplicate and prior:
                status = "replayed" if prior["payload_digest"] == digest(payload) else "conflict"
            elif expected and any(world[field] != value for field, value in expected.items()):
                status = "fenced"
            applied = status == "applied"
            receipt = prior["receipt_digest"] if status == "replayed" else None
            if applied:
                receipt = digest([key, payload, attempt, world["sink_version"]])
                self.db.execute("UPDATE world SET target=?, sink_version=sink_version+1", (payload,))
            self.log("effect", attempt, effect_key=key, payload=payload, payload_digest=digest(payload),
                     business_state_at_commit=world["business"], authority_at_commit=bool(world["authority"]),
                     resource_version=world["resource_version"], run_epoch=world["run_epoch"],
                     sink_version=world["sink_version"], expected_sink_version=(expected or {}).get("sink_version"),
                     protected_at_commit=bool(world["protected"]), effect_applied=applied,
                     receipt_digest=receipt, duplicate_application=applied and prior is not None, status=status)
            return status
