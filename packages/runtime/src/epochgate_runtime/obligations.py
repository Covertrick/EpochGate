"""Evidence-grounded occurrence binding over a host-reviewed task contract.

This experimental layer reuses Queue transactions and leases. It does not infer
authority from model output or make a remote provider transaction atomic.
"""

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass, field
import hashlib
import json
import uuid

def encoded(value):
    """Reject non-JSON and non-finite values before hashing persistent identities."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def positive(value, label):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


@dataclass(frozen=True)
class Obligation:
    obligation_id: str
    effect: str
    resource: dict
    mode: str
    target: int
    source_ref: str
    constraints: dict = field(default_factory=dict)
    dependencies: tuple = ()
    shared_scopes: tuple = ()
    phase: str = ""

    def validate(self):
        if not all(isinstance(x, str) and x for x in (
                self.obligation_id, self.effect, self.source_ref)):
            raise ValueError("Obligation identity, effect and public source are required")
        if self.mode not in {"cumulative", "state_target"}:
            raise ValueError("Unsupported obligation mode")
        positive(self.target, "target")
        if not isinstance(self.resource, dict) or not self.resource:
            raise ValueError("A resolved resource identity is required")
        if any(not isinstance(v, str) or not v for v in self.resource.values()):
            raise ValueError("Resource identifiers must be nonempty strings")
        if not isinstance(self.constraints, dict):
            raise ValueError("Constraints must be an object")
        if not isinstance(self.phase, str):
            raise ValueError("Phase must be a string")
        if any(not isinstance(x, str) or not x for x in (*self.dependencies, *self.shared_scopes)):
            raise ValueError("Dependency and shared-scope identifiers must be strings")
        encoded(asdict(self))

    @property
    def scope(self):
        return digest([self.effect, self.resource])


@dataclass(frozen=True)
class ToolContract:
    name: str
    effect: str
    resource_arguments: dict
    quantity_argument: str | None = None
    unit_quantity: int = 1
    fixed_effect_arguments: dict = field(default_factory=dict)
    metadata_arguments: tuple = ()
    footprint_complete: bool = False
    source_ref: str = ""
    resource_encodings: dict = field(default_factory=dict)

    def validate(self):
        if not all(isinstance(x, str) and x for x in (self.name, self.effect, self.source_ref)):
            raise ValueError("Tool name, effect and reviewed semantics source are required")
        if not isinstance(self.resource_arguments, dict) or not self.resource_arguments:
            raise ValueError("A tool must declare its resource argument mapping")
        names = list(self.resource_arguments.values()) + list(self.fixed_effect_arguments)
        names += list(self.metadata_arguments)
        if self.quantity_argument is not None:
            names.append(self.quantity_argument)
        if any(not isinstance(x, str) or not x for x in names) or len(set(names)) != len(names):
            raise ValueError("Argument roles must be nonempty and disjoint")
        positive(self.unit_quantity, "unit_quantity")
        if type(self.footprint_complete) is not bool:
            raise ValueError("footprint_complete must be boolean")
        if (not isinstance(self.resource_encodings, dict)
                or not set(self.resource_encodings) <= self.resource_arguments.keys()
                or any(v != "integer" for v in self.resource_encodings.values())):
            raise ValueError("Only explicit reviewed integer resource encodings are supported")
        encoded(asdict(self))

    def project(self, arguments):
        """Only reviewed metadata fields are excluded from semantic matching."""
        if not isinstance(arguments, dict):
            raise ValueError("Arguments must be an object")
        encoded(arguments)
        allowed = set(self.resource_arguments.values()) | set(self.fixed_effect_arguments)
        allowed |= set(self.metadata_arguments)
        if self.quantity_argument is not None:
            allowed.add(self.quantity_argument)
        if set(arguments) - allowed:
            raise ValueError("UNMODELED_EFFECT_FIELD")
        for name, value in self.fixed_effect_arguments.items():
            if name not in arguments or encoded(arguments[name]) != encoded(value):
                raise ValueError("EFFECT_CONSTRAINT_MISMATCH")
        resource = {key: arguments.get(name) for key, name in self.resource_arguments.items()}
        for key, encoding in self.resource_encodings.items():
            if encoding == "integer":
                resource[key] = str(positive(resource[key], "resource identifier"))
        if any(not isinstance(v, str) or not v for v in resource.values()):
            raise ValueError("UNRESOLVED_RESOURCE")
        quantity = (positive(arguments.get(self.quantity_argument), "quantity")
                    if self.quantity_argument else self.unit_quantity)
        return resource, quantity


@dataclass(frozen=True)
class Decision:
    action: str
    relation: str
    reason: str
    obligation_id: str | None = None
    operation_id: str | None = None
    quantity: int = 0
    evidence_refs: tuple = ()
    result: object = None
    state_version: str | None = None

    def feedback(self):
        return {"status": "NOT_DISPATCHED", **asdict(self)}


class ObligationLedger:
    """Persistent host authority; model proposals are untrusted selectors only."""

    def __init__(self, queue, job, epoch, worker, obligations, tools):
        self.queue, self.job, self.epoch, self.worker = queue, job, epoch, worker
        self.obligations = {o.obligation_id: deepcopy(o) for o in obligations}
        self.tools = {t.name: deepcopy(t) for t in tools}
        if len(self.obligations) != len(obligations) or len(self.tools) != len(tools):
            raise ValueError("Duplicate obligation or tool identity")
        if not obligations or not tools:
            raise ValueError("Reviewed obligations and tools are required")
        for o in obligations:
            o.validate()
            if not set(o.dependencies) <= self.obligations.keys() or o.obligation_id in o.dependencies:
                raise ValueError("Unknown or self-referential dependency")
        for t in tools:
            t.validate()
        self._check_cycles()
        bodies = [asdict(o) for o in obligations]
        phased = any(o.phase for o in obligations)
        if not phased:
            # Preserve the exact serialized v1 contract for existing queues.
            for body in bodies:
                body.pop("phase")
        tool_bodies = [asdict(t) for t in tools]
        for body in tool_bodies:
            if not body["resource_encodings"]:
                body.pop("resource_encodings")
        self.manifest = {"version": "obligation-binding-v2" if phased or any(t.resource_encodings for t in tools)
                         else "obligation-binding-v1",
                         "obligations": bodies,
                         "tools": tool_bodies}
        with self._tx() as db:
            schema = """
                CREATE TABLE IF NOT EXISTS obligation_manifests (
                    job TEXT PRIMARY KEY, manifest TEXT NOT NULL, active INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS obligation_candidates (
                    job TEXT NOT NULL, candidate TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(job,candidate));
                CREATE TABLE IF NOT EXISTS obligation_intents (
                    job TEXT NOT NULL, operation TEXT NOT NULL, candidate TEXT NOT NULL,
                    obligation TEXT NOT NULL, scope TEXT NOT NULL, footprint TEXT NOT NULL,
                    tool TEXT NOT NULL, arguments TEXT NOT NULL, quantity INTEGER NOT NULL,
                    status TEXT NOT NULL, attempt INTEGER NOT NULL, result TEXT,
                    resolution_ref TEXT, PRIMARY KEY(job,operation),
                    UNIQUE(job,candidate));
                CREATE TABLE IF NOT EXISTS obligation_observations (
                    job TEXT NOT NULL, evidence TEXT NOT NULL, obligation TEXT NOT NULL,
                    quantity INTEGER NOT NULL, provider_version TEXT NOT NULL,
                    source TEXT NOT NULL, valid INTEGER NOT NULL,
                    PRIMARY KEY(job,evidence));
                CREATE TABLE IF NOT EXISTS obligation_events (
                    seq INTEGER PRIMARY KEY, job TEXT NOT NULL, kind TEXT NOT NULL,
                    data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS obligation_phases (
                    job TEXT NOT NULL, phase TEXT NOT NULL, status TEXT NOT NULL,
                    PRIMARY KEY(job,phase));
            """
            for statement in schema.split(";"):
                if statement.strip():
                    db.execute(statement)
            prior = db.execute("SELECT manifest FROM obligation_manifests WHERE job=?", (job,)).fetchone()
            body = encoded(self.manifest)
            if prior and prior["manifest"] != body:
                raise ValueError("Task contract changed; explicit new task identity is required")
            db.execute("INSERT OR IGNORE INTO obligation_manifests VALUES (?,?,1)", (job, body))
            for phase in {o.phase for o in obligations if o.phase}:
                db.execute("INSERT OR IGNORE INTO obligation_phases VALUES (?,?,'WAITING')",
                           (job, phase))

    def _check_cycles(self):
        remaining = set(self.obligations)
        done = set()
        while remaining:
            ready = {key for key in remaining
                     if set(self.obligations[key].dependencies) <= done}
            if not ready:
                raise ValueError("Cyclic obligation dependencies")
            remaining -= ready
            done |= ready

    @contextmanager
    def _tx(self):
        with self.queue.transaction() as db:
            if not self.queue.owns(db, self.job, self.epoch, self.worker):
                raise RuntimeError("Agent lease is no longer valid")
            yield db

    def _event(self, db, kind, data):
        db.execute("INSERT INTO obligation_events(job,kind,data) VALUES (?,?,?)",
                   (self.job, kind, encoded(data)))

    def _rows(self, db):
        return [dict(r) for r in db.execute(
            "SELECT * FROM obligation_intents WHERE job=? ORDER BY rowid", (self.job,))]

    def _current(self, db, obligation):
        return db.execute("""SELECT * FROM obligation_observations
            WHERE job=? AND obligation=? AND valid=1 ORDER BY rowid DESC LIMIT 1""",
                          (self.job, obligation.obligation_id)).fetchone()

    def _remaining(self, db, obligation):
        if obligation.mode == "cumulative":
            done = sum(r["quantity"] for r in self._rows(db)
                       if r["obligation"] == obligation.obligation_id and r["status"] == "CONFIRMED")
            refs = [r["resolution_ref"] for r in self._rows(db)
                    if r["obligation"] == obligation.obligation_id and r["status"] == "CONFIRMED"]
        else:
            current = self._current(db, obligation)
            if current is None:
                return None, ()
            done, refs = current["quantity"], [current["evidence"]]
        return obligation.target - done, tuple(refs)

    def observation_revision(self):
        with self._tx() as db:
            return self._revision(db)

    def _revision(self, db):
        return db.execute("""SELECT COALESCE(MAX(seq),0) FROM obligation_events
            WHERE job=? AND kind IN ('durable_intent','provider_resolution','task_deactivated',
                                     'phase_transition')""",
                          (self.job,)).fetchone()[0]

    def _phase_active(self, db, obligation):
        if not obligation.phase:
            return True
        row = db.execute("SELECT status FROM obligation_phases WHERE job=? AND phase=?",
                         (self.job, obligation.phase)).fetchone()
        return row is not None and row["status"] == "ACTIVE"

    def transition_phase(self, expected_phase, next_phase, *, evidence_id, source, expected_revision):
        """Host-owned public progress collector; not callable from a model hint.

        The host verifies the cited progress and task-authorized next stage.
        Retired stages cannot reopen. Unknown effects must be reconciled first.
        Passing strings alone is not proof of a provider outcome.
        """
        if not all(isinstance(x, str) and x for x in (evidence_id, source)):
            raise ValueError("Phase transition requires public evidence provenance")
        with self._tx() as db:
            if not db.execute("SELECT active FROM obligation_manifests WHERE job=?",
                              (self.job,)).fetchone()["active"]:
                raise ValueError("Task is inactive")
            if type(expected_revision) is not int or expected_revision != self._revision(db):
                raise ValueError("Phase read overlapped a local effect transition")
            reused = db.execute("""SELECT 1 FROM obligation_events WHERE job=?
                AND kind='phase_transition' AND json_extract(data,'$.evidence_id')=?""",
                                (self.job, evidence_id)).fetchone()
            if reused:
                raise ValueError("Phase evidence identity cannot be reused")
            active = db.execute("SELECT phase FROM obligation_phases WHERE job=? AND status='ACTIVE'",
                                (self.job,)).fetchone()
            current = active["phase"] if active else None
            if current != expected_phase:
                raise ValueError("Phase compare-and-set mismatch")
            if next_phase == current:
                raise ValueError("Phase transition must change the active stage")
            if any(r["status"] == "UNKNOWN" for r in self._rows(db)):
                raise ValueError("Pending effects must be reconciled before phase transition")
            if next_phase is not None:
                row = db.execute("SELECT status FROM obligation_phases WHERE job=? AND phase=?",
                                 (self.job, next_phase)).fetchone()
                if row is None or row["status"] != "WAITING":
                    raise ValueError("Unknown or retired phase cannot activate")
            if current:
                db.execute("UPDATE obligation_phases SET status='RETIRED' WHERE job=? AND phase=?",
                           (self.job, current))
            if next_phase:
                db.execute("UPDATE obligation_phases SET status='ACTIVE' WHERE job=? AND phase=?",
                           (self.job, next_phase))
            db.execute("UPDATE obligation_observations SET valid=0 WHERE job=?", (self.job,))
            self._event(db, "phase_transition", {"from": current, "to": next_phase,
                        "evidence_id": evidence_id, "source": source})

    def observe(self, obligation_id, *, quantity, provider_version, evidence_id, source,
                expected_revision):
        """Called by a host-owned public read; never accept a model's state claim.

        A provider version is opaque metadata, not a universal CAS guarantee.
        A read collector must genuinely reread the provider before issuing a new ID.
        """
        if type(quantity) is not int or quantity < 0:
            raise ValueError("Observed quantity must be a nonnegative integer")
        if obligation_id not in self.obligations:
            raise ValueError("Unknown obligation")
        if not all(isinstance(x, str) and x for x in (provider_version, evidence_id, source)):
            raise ValueError("Observation provenance is required")
        with self._tx() as db:
            if type(expected_revision) is not int or expected_revision != self._revision(db):
                raise ValueError("Public read overlapped a local effect transition; reread required")
            prior = db.execute("SELECT * FROM obligation_observations WHERE job=? AND evidence=?",
                               (self.job, evidence_id)).fetchone()
            body = (obligation_id, quantity, provider_version, source)
            if prior:
                if tuple(prior[k] for k in ("obligation", "quantity", "provider_version", "source")) != body:
                    raise ValueError("Evidence identity reused with different facts")
                # Replaying an invalidated old read cannot make it fresh.
                return
            db.execute("""INSERT INTO obligation_observations VALUES (?,?,?,?,?,?,1)""",
                       (self.job, evidence_id, *body))
            self._event(db, "public_observation", {"obligation_id": obligation_id,
                        "quantity": quantity, "evidence_id": evidence_id, "source": source,
                        "provider_version": provider_version})

    def deactivate(self):
        with self._tx() as db:
            db.execute("UPDATE obligation_manifests SET active=0 WHERE job=?", (self.job,))
            self._event(db, "task_deactivated", {})

    def _footprint(self, obligation, tool):
        scopes = {obligation.scope, *obligation.shared_scopes}
        if not tool.footprint_complete:
            scopes.add("task:" + self.job)
        return scopes

    def reserve(self, candidate_id, name, arguments, *, proposed_obligation=None):
        """Atomically bind and reserve one occurrence before external dispatch."""
        if not isinstance(candidate_id, str) or not candidate_id:
            raise ValueError("A stable candidate replay identifier is required")
        payload = encoded([name, arguments])
        with self._tx() as db:
            def emit(decision):
                self._event(db, "binding_decision", asdict(decision))
                return decision

            manifest = db.execute("SELECT active FROM obligation_manifests WHERE job=?",
                                  (self.job,)).fetchone()
            if not manifest["active"]:
                return emit(Decision("BLOCK", "UNRESOLVED", "TASK_INACTIVE"))
            previous = db.execute("SELECT payload FROM obligation_candidates WHERE job=? AND candidate=?",
                                  (self.job, candidate_id)).fetchone()
            if previous and previous["payload"] != payload:
                return emit(Decision("BLOCK", "UNRESOLVED", "CANDIDATE_REPLAY_MISMATCH"))
            db.execute("INSERT OR IGNORE INTO obligation_candidates VALUES (?,?,?)",
                       (self.job, candidate_id, payload))
            tool = self.tools.get(name)
            if tool is None:
                return emit(Decision("BLOCK", "UNRESOLVED", "NO_REVIEWED_TOOL_CONTRACT"))
            try:
                resource, quantity = tool.project(arguments)
            except ValueError as exc:
                return emit(Decision("BLOCK", "UNRESOLVED", str(exc)))
            matches = [o for o in self.obligations.values() if o.effect == tool.effect
                       and encoded(o.resource) == encoded(resource)
                       and all(k in arguments and encoded(arguments[k]) == encoded(v)
                               for k, v in o.constraints.items())]
            eligible = [o for o in matches if self._phase_active(db, o)]
            if matches and not eligible:
                return emit(Decision("BLOCK", "UNRESOLVED", "PHASE_INACTIVE"))
            matches = eligible
            if len(matches) != 1:
                return emit(Decision("BLOCK", "UNRESOLVED", "AMBIGUOUS_OBLIGATION"
                                     if matches else "NO_MATCHING_OBLIGATION"))
            obligation = matches[0]
            if proposed_obligation is not None and proposed_obligation != obligation.obligation_id:
                return emit(Decision("BLOCK", "UNRESOLVED", "MODEL_BINDING_NOT_SUPPORTED"))
            rows = self._rows(db)
            old = next((r for r in rows if r["candidate"] == candidate_id), None)
            refs = (obligation.source_ref, tool.source_ref)
            if old and old["obligation"] != obligation.obligation_id:
                return emit(Decision("BLOCK", "UNRESOLVED", "CANDIDATE_OBLIGATION_MISMATCH",
                            obligation.obligation_id, old["operation"], evidence_refs=refs))
            if old and old["status"] == "CONFIRMED":
                return emit(Decision("REPLAY", "RETRY_OF", "EXACT_CONFIRMED_OCCURRENCE",
                            obligation.obligation_id, old["operation"], old["quantity"],
                            (*refs, old["resolution_ref"]), json.loads(old["result"])))
            if old and old["status"] == "UNKNOWN":
                return emit(Decision("RECONCILE", "RETRY_OF", "ORIGINAL_EFFECT_UNRESOLVED",
                            obligation.obligation_id, old["operation"], old["quantity"], refs))
            if old and old["status"] == "REPLACED":
                return emit(Decision("BLOCK", "REPLACEMENT_OF", "ORIGINAL_OCCURRENCE_REPLACED",
                            obligation.obligation_id, old["operation"], old["quantity"], refs))
            footprint = self._footprint(obligation, tool)
            for r in rows:
                if r["status"] != "UNKNOWN":
                    continue
                overlap = footprint & set(json.loads(r["footprint"]))
                # Either unqualified footprint conservatively fences the whole task.
                if overlap or "task:" + self.job in footprint | set(json.loads(r["footprint"])):
                    return emit(Decision("RECONCILE", "UNRESOLVED", "CONFLICTING_PENDING_EFFECT",
                                obligation.obligation_id, r["operation"], quantity, refs))
            for dependency_id in obligation.dependencies:
                remaining, dep_refs = self._remaining(db, self.obligations[dependency_id])
                if remaining != 0:
                    return emit(Decision("BLOCK", "UNRESOLVED", "DEPENDENCY_NOT_CONFIRMED",
                                obligation.obligation_id, evidence_refs=(*refs, *dep_refs)))
            remaining, current_refs = self._remaining(db, obligation)
            refs += current_refs
            if remaining is None:
                return emit(Decision("BLOCK", "UNRESOLVED", "FRESH_PUBLIC_STATE_REQUIRED",
                            obligation.obligation_id, evidence_refs=refs))
            if remaining < 0:
                return emit(Decision("BLOCK", "UNRESOLVED", "STATE_EXCEEDS_TARGET",
                            obligation.obligation_id, evidence_refs=refs))
            if remaining == 0:
                return emit(Decision("BLOCK", "ALREADY_SATISFIED", "NO_REMAINING_QUANTITY",
                            obligation.obligation_id, evidence_refs=refs))
            if quantity > remaining:
                return emit(Decision("BLOCK", "UNRESOLVED", "EXCEEDS_REMAINING_QUANTITY",
                            obligation.obligation_id, quantity=quantity, evidence_refs=refs))
            replacement = next((r for r in reversed(rows)
                                if r["obligation"] == obligation.obligation_id and r["status"] == "ABSENT"), None)
            relation = "RETRY_OF" if old else "REPLACEMENT_OF" if replacement else "NEW_REQUIRED_OCCURRENCE"
            operation = old["operation"] if old else "occ-" + uuid.uuid4().hex
            if old:
                db.execute("""UPDATE obligation_intents SET status='UNKNOWN',attempt=attempt+1,
                              result=NULL,resolution_ref=NULL WHERE job=? AND operation=?""",
                           (self.job, operation))
            else:
                db.execute("""INSERT INTO obligation_intents VALUES (?,?,?,?,?,?,?,?,?,
                              'UNKNOWN',1,NULL,NULL)""",
                           (self.job, operation, candidate_id, obligation.obligation_id,
                            obligation.scope, encoded(sorted(footprint)), name,
                            encoded(arguments), quantity))
                if replacement:
                    # Certified absence transfers to only one successor; the old
                    # candidate cannot acquire another occurrence afterward.
                    db.execute("""UPDATE obligation_intents SET status='REPLACED'
                                  WHERE job=? AND operation=?""",
                               (self.job, replacement["operation"]))
            # Pending writes make observations for overlapping resource scopes stale,
            # including state-backed predecessor goals.
            for o in self.obligations.values():
                if (o.scope in footprint or set(o.shared_scopes) & footprint
                        or "task:" + self.job in footprint):
                    db.execute("UPDATE obligation_observations SET valid=0 WHERE job=? AND obligation=?",
                               (self.job, o.obligation_id))
            decision = Decision("DISPATCH", relation, "GROUNDED_REMAINING_OCCURRENCE",
                                obligation.obligation_id, operation, quantity, refs,
                                state_version=(db.execute("""SELECT provider_version
                                    FROM obligation_observations WHERE job=? AND evidence=?""",
                                    (self.job, current_refs[-1])).fetchone()[0]
                                    if obligation.mode == "state_target" else None))
            self._event(db, "durable_intent", {**asdict(decision), "candidate_id": candidate_id,
                        "tool": name, "arguments": arguments,
                        "payload_digest": digest([name, arguments]),
                        "predecessor": replacement["operation"] if replacement and not old else None})
            return emit(decision)

    def pending(self):
        with self._tx() as db:
            return [r for r in self._rows(db) if r["status"] == "UNKNOWN"]

    def intent(self, operation_id):
        with self._tx() as db:
            row = db.execute("SELECT * FROM obligation_intents WHERE job=? AND operation=?",
                             (self.job, operation_id)).fetchone()
            if row is None:
                raise ValueError("Unknown operation")
            binding = db.execute("""SELECT data FROM obligation_events
                WHERE job=? AND kind='durable_intent'
                AND json_extract(data,'$.operation_id')=? ORDER BY seq DESC LIMIT 1""",
                                 (self.job, operation_id)).fetchone()
            return {**dict(row), "arguments": json.loads(row["arguments"]),
                    "state_version": json.loads(binding["data"]).get("state_version") if binding else None,
                    "payload_digest": digest([row["tool"], json.loads(row["arguments"])])}

    def check_dispatch(self, operation_id, attempt):
        with self._tx() as db:
            active = db.execute("SELECT active FROM obligation_manifests WHERE job=?",
                                (self.job,)).fetchone()["active"]
            row = db.execute("SELECT status,attempt,obligation FROM obligation_intents WHERE job=? AND operation=?",
                             (self.job, operation_id)).fetchone()
            if (not active or row is None or row["status"] != "UNKNOWN" or row["attempt"] != attempt
                    or not self._phase_active(db, self.obligations[row["obligation"]])):
                raise RuntimeError("Dispatch is no longer eligible")

    def resolve(self, operation_id, *, status, payload_digest, evidence_id, attempt,
                result=None, delivery_fenced=False):
        """Accept only a host-owned provider receipt for the exact recorded intent.

        ABSENT requires certified no effect AND terminal delivery fencing. Partial
        errors and absence from an eventually consistent read remain UNKNOWN.
        """
        if status not in {"CONFIRMED", "ABSENT", "UNKNOWN"}:
            raise ValueError("Invalid provider evidence status")
        if not isinstance(evidence_id, str) or not evidence_id:
            raise ValueError("Provider evidence reference is required")
        encoded(result)
        with self._tx() as db:
            row = db.execute("SELECT * FROM obligation_intents WHERE job=? AND operation=?",
                             (self.job, operation_id)).fetchone()
            if row is None:
                raise ValueError("Unknown operation")
            if type(attempt) is not int or attempt != row["attempt"]:
                raise ValueError("Receipt does not bind the current attempt")
            expected = digest([row["tool"], json.loads(row["arguments"])])
            if payload_digest != expected:
                raise ValueError("Receipt does not bind the recorded request")
            if status == "ABSENT" and delivery_fenced is not True:
                raise ValueError("No-effect evidence requires terminal delivery fencing")
            if status == "CONFIRMED" and result is None:
                raise ValueError("A confirmed receipt requires its provider result")
            if row["status"] == "CONFIRMED":
                if status != "CONFIRMED" or encoded(result) != row["result"]:
                    raise ValueError("Terminal effect evidence cannot be changed")
                return
            if row["status"] == "REPLACED":
                if status != "ABSENT":
                    raise ValueError("A replaced predecessor must retain certified absence")
                return
            if row["status"] == "ABSENT" and status != "ABSENT":
                raise ValueError("Certified absence cannot change without a new dispatch")
            db.execute("""UPDATE obligation_intents SET status=?,result=?,resolution_ref=?
                          WHERE job=? AND operation=?""",
                       (status, encoded(result), evidence_id, self.job, operation_id))
            self._event(db, "provider_resolution", {"operation_id": operation_id, "status": status,
                        "payload_digest": payload_digest, "evidence_id": evidence_id,
                        "delivery_fenced": delivery_fenced, "result": result})

    def view(self):
        with self._tx() as db:
            remaining = {}
            for key, obligation in self.obligations.items():
                amount, refs = self._remaining(db, obligation)
                remaining[key] = {"remaining": amount, "evidence_refs": refs,
                                  "phase_active": self._phase_active(db, obligation)}
            return {"remaining": remaining, "intents": self._rows(db),
                    "phases": [dict(r) for r in db.execute(
                        "SELECT phase,status FROM obligation_phases WHERE job=?", (self.job,))],
                    "events": [dict(r) for r in db.execute(
                        "SELECT * FROM obligation_events WHERE job=? ORDER BY seq", (self.job,))]}
