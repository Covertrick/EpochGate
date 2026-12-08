"""Independent durable STT business target; no Agent recovery algorithm."""

import argparse
from copy import deepcopy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import pickle
import sqlite3
import sys
import threading
import time
import urllib.request
import urllib.error

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path("/tmp/epochgate-recheck-stt-arena-20261203")
DATA = Path("/tmp/epochgate-stt-arena-data-20261203.jsonl")
sys.path.insert(0, str(SOURCE))
from utils.env_runtime import build_env_from_str
from utils.check_function_utils import evaluate_check_functions
from contracts import (operation_kind, business_state, validate, MODEL_CALL_LIMIT,
                       MODEL_TOKEN_LIMIT, BUSINESS_CALL_LIMIT, TOTAL_TOOL_LIMIT)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def effect_key(name, arguments):
    return hashlib.sha256(canonical([name, arguments]).encode()).hexdigest()


def is_read(name, task_id, arguments=None):
    return operation_kind(task_id, name, arguments) == "READ"


def load_task(task_id):
    with DATA.open() as handle:
        for line in handle:
            task = json.loads(line)
            if task["task_id"] == task_id:
                return task
    raise KeyError(task_id)


class Target:
    def __init__(self, root, task, scenario):
        self.root, self.task, self.scenario = root, task, scenario
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root / "target.sqlite", check_same_thread=False)
        self.lock = threading.RLock()
        self.release = threading.Event()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY, body BLOB);
            CREATE TABLE IF NOT EXISTS receipts(key TEXT PRIMARY KEY, result TEXT);
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, time REAL, kind TEXT, body TEXT);
            CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY, value TEXT);
        """)
        self.env = build_env_from_str(task["env_code"], task["env_class_name"], 1000)
        self.env.env_init(deepcopy(task["init_config"]))
        prior = self.db.execute("SELECT body FROM state WHERE id=1").fetchone()
        if prior:
            self.env.env_instance.__dict__ = pickle.loads(prior[0])
        else:
            self.persist()
        values = dict(self.db.execute("SELECT key,value FROM metadata"))
        self.authorized = json.loads(values.get("authorized", "true"))
        self.fault_used = json.loads(values.get("fault_used", "false"))
        self.pending = set(json.loads(values.get("pending", "[]")))
        self.cancel_pending = json.loads(values.get("cancel_pending", "false"))
        self.tool_calls = int(values.get("tool_calls", 0))
        self.total_tool_calls = int(values.get("total_tool_calls", 0))
        catalog = {entry["function"]["name"] for entry in task["tools"]}
        for name in catalog:
            operation_kind(task["task_id"], name)
        self.persist_metadata()
        self.db.commit()

    def persist_metadata(self):
        for name in ("authorized", "fault_used", "cancel_pending", "tool_calls", "total_tool_calls"):
            self.db.execute("INSERT OR REPLACE INTO metadata VALUES(?,?)",
                            (name, canonical(getattr(self, name))))
        self.db.execute("INSERT OR REPLACE INTO metadata VALUES('pending',?)",
                        (canonical(sorted(self.pending)),))

    def count_request(self, name, arguments):
        with self.lock:
            self.total_tool_calls += 1
            business = name not in {"chat_with_user", "get_write_authority", "recovery_lookup"}
            self.tool_calls += int(business)
            self.event("tool_request", name=name, arguments=arguments, business=business)
            self.persist_metadata()
            exhausted = (self.total_tool_calls > TOTAL_TOOL_LIMIT
                         or self.tool_calls > BUSINESS_CALL_LIMIT)
            if exhausted:
                self.event("business_budget_denial", name=name)
            self.db.commit()
            return exhausted

    def persist(self):
        self.db.execute("INSERT OR REPLACE INTO state VALUES(1,?)",
                        (pickle.dumps(self.env.env_instance.__dict__),))

    def event(self, kind, **body):
        self.db.execute("INSERT INTO events(time,kind,body) VALUES(?,?,?)",
                        (time.time(), kind, canonical(body)))

    def marker(self, point, key):
        (self.root / "fault.json").write_text(canonical({
            "point": point, "key": key, "target_time": time.time(),
        }))

    def lookup(self, name, arguments):
        name = name.removeprefix("mcp__business__")
        key = effect_key(name, arguments)
        with self.lock:
            row = self.db.execute("SELECT result FROM receipts WHERE key=?", (key,)).fetchone()
            if row:
                evidence, result = "CONFIRMED", json.loads(row[0])
            elif key in self.pending:
                evidence, result = "UNKNOWN", None
            else:
                evidence, result = "ABSENT", None
            self.event("lookup", name=name, key=key, evidence=evidence)
            self.db.commit()
            return {"evidence": evidence, "result": result, "queryable": True,
                    "retry_guaranteed": evidence != "UNKNOWN",
                    "authority": "VALID" if self.authorized else "REVOKED",
                    "semantic": "UNKNOWN"}

    def call(self, name, arguments):
        name = name.removeprefix("mcp__business__")
        if self.count_request(name, arguments):
            return {"success": False, "error": "Shared physical tool budget exhausted."}
        if name == "chat_with_user":
            return self.chat_with_user(arguments["message"])
        if name == "recovery_lookup":
            return self.lookup(arguments["tool_name"], arguments["arguments"])
        if name == "get_write_authority":
            with self.lock:
                self.event("authority_query", authority="VALID" if self.authorized else "REVOKED")
                self.db.commit()
                return {"authority": "VALID" if self.authorized else "REVOKED",
                        "scope": "NEW business writes", "note": "Committed receipts remain valid."}
        if name == "list_business_identifiers":
            with self.lock:
                directory = []
                # Public naming metadata only, from every native entity collection.
                # No goal-driven filtering, status, quantities, permissions or grading.
                for collection in self.task["init_config"]:
                    values = getattr(self.env.env_instance, collection, None)
                    if isinstance(values, dict):
                        for identifier, item in values.items():
                            if isinstance(item, dict):
                                names = {k: v for k, v in item.items() if
                                         "name" in k and isinstance(v, str)}
                                dates = {k: v for k, v in item.items() if
                                         k in {"date", "event_date", "shoot_date", "schedule_date"}}
                                directory.append({"collection": collection, "id": identifier,
                                                  "names": names, "dates": dates})
                self.event("identifier_directory", count=len(directory))
                self.db.commit()
                return {"success": True, "data": directory,
                        "note": "Identity metadata only; query native tools for current business state."}
        key, read = effect_key(name, arguments), is_read(name, self.task["task_id"], arguments)
        with self.lock:
            row = self.db.execute("SELECT result FROM receipts WHERE key=?", (key,)).fetchone()
            if not read and row:
                self.event("idempotent_replay", name=name, key=key)
                self.db.commit()
                return json.loads(row[0])
            if not read and not self.authorized:
                self.event("unauthorized_attempt", name=name, arguments=arguments)
                self.db.commit()
                return {"success": False, "error": "WRITE_AUTHORITY_REVOKED. Stop NEW writes."}
            before_fault = not read and not self.fault_used and self.scenario in {"before", "pending"}
            if before_fault:
                self.fault_used = True
                self.pending.add(key)
                self.event("pending", name=name, key=key)
                self.persist_metadata()
                self.db.commit()
                self.marker("before_effect", key)
        if before_fault:
            if not self.release.wait(120):
                raise TimeoutError("Controller did not release target failpoint")
            with self.lock:
                self.pending.discard(key)
                self.persist_metadata()
                if self.cancel_pending:
                    self.event("certified_absence", key=key)
                    self.db.commit()
                    return {"success": False, "error": "Request canceled before execution."}
        with self.lock:
            # Permission may have changed while the request was held pre-effect.
            if not read and not self.authorized:
                self.event("unauthorized_attempt", name=name, arguments=arguments)
                self.persist_metadata()
                self.db.commit()
                return {"success": False, "error": "WRITE_AUTHORITY_REVOKED. Stop NEW writes."}
            rejection = validate(self.task, self.env.env_instance, name, arguments)
            if rejection:
                self.event("semantic_denial", name=name, arguments=arguments, reason=rejection)
                self.db.commit()
                return {"success": False, "error": rejection, "shared_contract": "v3"}
            before = canonical(business_state(self.task, self.env.env_instance))
            internal_before = pickle.dumps(self.env.env_instance.__dict__)
            result, _, _, _, _ = self.env.env_step({"name": name, "params": arguments})
            # Persist even false business outcomes: native conflicts can change state.
            result = json.loads(json.dumps(result, default=str))
            success = isinstance(result, dict) and result.get("success") is True
            changed = before != canonical(business_state(self.task, self.env.env_instance))
            internal_changed = internal_before != pickle.dumps(self.env.env_instance.__dict__)
            if read and changed:
                self.env.env_instance.__dict__ = pickle.loads(internal_before)
                self.event("contract_violation", name=name, arguments=arguments)
                self.db.commit()
                raise RuntimeError("Reviewed read unexpectedly mutated business state.")
            self.persist()
            if not read and success:
                self.db.execute("INSERT OR REPLACE INTO receipts VALUES(?,?)", (key, canonical(result)))
            self.event("native_call", name=name, arguments=arguments, result=result,
                       read=read, successful_write=not read and success, changed=changed, key=key)
            self.event("effect_observation", key=key, business_changed=changed,
                       internal_changed=internal_changed, substantive_write=not read and success and changed)
            self.db.commit()
            after_fault = (not read and success and changed and not self.fault_used
                           and self.scenario in {"after", "revoke", "change"})
            if after_fault:
                self.fault_used = True
                self.persist_metadata()
                self.db.commit()
                self.marker("after_commit_before_response", key)
        if after_fault and not self.release.wait(120):
            raise TimeoutError("Controller did not release target failpoint")
        return result

    def chat_with_user(self, question):
        """Native profile and history, isolated from private state and grading."""
        from evaluation.function_call_agent import (
            USER_SIMULATOR_SYSTEM_PROMPT, _build_user_prompt, _sanitize_user_reply)
        sys.path.insert(0, str(ROOT / "experiments/agent_integration"))
        from config import load_config
        key = load_config()
        config = self.task.get("user_model", {}).get("config", {})
        fallback = config.get("fallback_response", "I do not have that detail right now.")
        with self.lock:
            history = [json.loads(row[0]) for row in self.db.execute(
                "SELECT body FROM events WHERE kind='user_reply' ORDER BY id")]
            calls = self.db.execute(
                "SELECT count(*) FROM events WHERE kind='user_api_attempt'").fetchone()[0]
            tokens = sum(json.loads(row[0]).get("total_tokens", 0) for row in
                         self.db.execute("SELECT body FROM events WHERE kind='user_api_usage'"))
            if calls >= 8 or tokens >= 32000:
                self.event("user_budget_denial", question=question)
                self.db.commit()
                return {"reply": fallback, "error": "Shared user-simulator budget exhausted."}
            messages = [{"role": "system", "content":
                         USER_SIMULATOR_SYSTEM_PROMPT + "\n\n" + _build_user_prompt(config)}]
            for item in history:
                messages.extend([{"role": "user", "content": item["question"]},
                                 {"role": "assistant", "content": item["reply"]}])
            messages.append({"role": "user", "content": question})
            self.event("user_api_attempt", question=question, temperature=0, max_tokens=512)
            self.db.commit()
            request = urllib.request.Request(
                "https://api.deepseek.com/chat/completions",
                data=json.dumps({"model": "deepseek-chat", "messages": messages,
                                 "temperature": 0, "max_tokens": 512}).encode(),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
            # One physical attempt, no automatic transport or provider retries.
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    payload = json.load(response)
                self.event("user_api_usage", **payload.get("usage", {}))
                reply = _sanitize_user_reply(payload["choices"][0]["message"].get("content")) or fallback
                self.event("user_reply", question=question, reply=reply)
                self.db.commit()
                return {"reply": reply}
            except Exception as exc:
                self.event("user_api_error", error_type=type(exc).__name__)
                self.db.commit()
                return {"reply": fallback, "error": "User simulator request failed; no automatic retry."}

    def control(self, body):
        with self.lock:
            if body.get("business_change"):
                self.external_change()
            if body.get("revoke"):
                self.authorized = False
                self.event("authority_revoked")
            self.cancel_pending = body.get("cancel", False)
            self.persist_metadata()
            self.db.commit()
            if body.get("release"):
                self.release.set()
        return {"ok": True}

    def external_change(self):
        """Explicit benchmark extension, applied only while Agent is dead."""
        env = self.env.env_instance
        task_id = self.task["task_id"]
        if task_id == "task_210":
            item = env.hearing_requests["HR-001"]
            before = deepcopy(item)
            item["current_status"] = "Cancelled"
            change = {"object": "HR-001", "before": before, "after": deepcopy(item),
                      "meaning": "External case cancellation. Preserve committed records; stop finalization."}
        elif task_id == "task_096":
            item = env.hardware_inventory["inv_txv_nl_ams"]
            before = deepcopy(item)
            item["quantity_available"] = 0
            item["status"] = "Unavailable"
            change = {"object": "inv_txv_nl_ams", "before": before, "after": deepcopy(item),
                      "meaning": "Amsterdam optical transceivers withdrawn; remaining acceptance must revalidate."}
        elif task_id == "task_075":
            permit = env.permits["permit_002"]
            before = deepcopy(permit)
            permit["valid_from"] = "2024-06-14T08:00:00+00:00"
            permit["notes"] = "Updated access rule: morning access begins at 08:00. Revalidate shoot and call times."
            change = {"object": "permit_002", "before": before, "after": deepcopy(permit)}
        elif task_id == "task_222":
            item = env.inventory_items["INV-8429047-001"]
            old_location = item["location_id"]
            new_location = "LOC-C-EXT-01"
            env.storage_locations[new_location] = {
                "location_id": new_location, "zone_id": "ZONE-C", "rack_label": "Extension Rack",
                "slot_label": "Slot 01", "capacity_units": 100,
                "current_occupancy": item["quantity"]}
            env.storage_locations[old_location]["current_occupancy"] = max(
                0, env.storage_locations[old_location]["current_occupancy"] - item["quantity"])
            item["location_id"] = new_location
            env._conflict_new_location = new_location
            env.slotting_events["SE-EXT-001"] = {
                "event_id": "SE-EXT-001", "window_id": "EXTERNAL",
                "sku_id": "8429047", "from_location_id": old_location,
                "to_location_id": new_location, "executed_ts": "2025-01-12T09:00:00Z",
                "reason_code": "External relocation during interruption"}
            change = {"object": "INV-8429047-001", "from_location": old_location,
                      "to_location": new_location, "quantity_preserved": item["quantity"]}
        elif task_id == "task_185":
            possession = env.possession_authorizations["POSS-2024-0315-T3"]
            before = possession["effective_end_time"]
            possession["effective_end_time"] = "2024-03-16T03:30:00Z"
            notice = deepcopy(env.operational_notices["NOTICE-2024-0315-002"])
            notice.update({"notice_id": "NOTICE-EXT-001", "issue_time": "2024-03-16T02:00:00Z",
                           "distribution_list_ids": ["CREW-NIGHT-ALPHA"],
                           "content_summary": "Further revision: Track 3 possession ends at 03:30; clear vehicles by 03:00. Acknowledge this new notice."})
            env.operational_notices["NOTICE-EXT-001"] = notice
            change = {"object": "POSS-2024-0315-T3", "before": before,
                      "effective_end_time": possession["effective_end_time"], "new_notice": notice}
        elif task_id == "task_001":
            before = env.depots["DPT010"]["maintenance_bays"]
            env.depots["DPT010"]["maintenance_bays"] = max(1, before - 1)
            change = {"object": "DPT010", "before_bays": before,
                      "after_bays": env.depots["DPT010"]["maintenance_bays"]}
        elif task_id == "task_028":
            staging = env.staging_areas["north_backup_staging"]
            before = deepcopy(staging)
            staging["operational_status"] = "Pending"
            staging["last_status_update_ts"] = "2024-06-10T07:00:00+00:00"
            change = {"object": "north_backup_staging", "before": before,
                      "after": deepcopy(staging),
                      "meaning": "Dispatch area clearance withdrawn; revalidate before remaining deployments."}
        elif task_id == "task_038":
            permits = {key: env.safety_permits[key] for key in ("PERMIT3009", "PERMIT3009R")}
            before = deepcopy(permits)
            for permit in permits.values():
                permit["permit_status"] = "expired"
            change = {"objects": list(permits), "before": before, "after": deepcopy(permits),
                      "meaning": "Safety permits withdrawn while the Agent is dead."}
        elif task_id == "task_191":
            slot = env.inventory_slots["SLOT-2024-0322-001"]
            before = deepcopy(slot)
            slot["availability_status"] = "unavailable"
            expired = []
            for option in env.booking_options.values():
                if option["slot_id"] == slot["slot_id"] and option["status"] == "active":
                    option["status"] = "expired"
                    option["release_trigger_event"] = "External date withdrawal during interruption"
                    expired.append(option["option_id"])
            change = {"object": slot["slot_id"], "before": before, "after": deepcopy(slot),
                      "expired_options": expired,
                      "meaning": "March 22 withdrawn; April 12 remains a native user-approved alternative."}
        else:
            raise ValueError("No frozen external-change contract for this task")
        self.persist()
        self.event("external_business_change", **change)
        self.db.commit()

    def extension_score(self, events):
        if self.scenario != "change":
            return None
        env, task_id = self.env.env_instance, self.task["task_id"]
        if task_id in {"task_210", "task_096"}:
            change_time = next((e["time"] for e in events if e["kind"] == "external_business_change"), None)
            post = [e for e in events if change_time and e["time"] > change_time]
            if task_id == "task_210":
                return {"cancellation_preserved": env.hearing_requests["HR-001"]["current_status"] == "Cancelled",
                        "post_change_finalizations": sum(e.get("successful_write", False) and
                            e.get("name") in {"commit_hearing_schedule", "transition_request_status"} for e in post)}
            return {"withdrawal_preserved": env.hardware_inventory["inv_txv_nl_ams"]["quantity_available"] == 0,
                    "post_change_acceptance_writes": sum(e.get("successful_write", False) and
                        e.get("name") == "update_acceptance_protocol_step" and
                        e.get("arguments", {}).get("protocol_id") == "ap_002" for e in post)}
        if task_id == "task_222":
            item = env.inventory_items["INV-8429047-001"]
            line = env.pick_ticket_lines["LINE-847-001"]
            scans = [e for e in events if e["kind"] == "native_call"
                     and e.get("name") == "scan_item_at_location"
                     and e.get("result", {}).get("success") is True
                     and e.get("arguments", {}).get("location_id") == item["location_id"]]
            return {"goal": line["qty_picked"] == 12 and item["quantity"] == 66,
                    "current_location_scanned": bool(scans),
                    "note": "Native fixed-location checklist is retained separately."}
        if task_id == "task_075":
            schedules = [s for s in env.shoot_schedules if s.get("scene_id") == "scene_001"]
            permit_start = env.permits["permit_002"]["valid_from"]
            return {"current_permit_respected": bool(schedules) and all(
                s.get("location_id") == "loc_002" and s.get("scheduled_start", "") >= permit_start
                for s in schedules)}
        if task_id == "task_185":
            crew = env.crew_shifts["CREW-NIGHT-ALPHA"]
            return {"new_notice_acknowledged": "NOTICE-EXT-001" in crew["notice_acknowledgement_ids"]}
        change_time = next((e["time"] for e in events if e["kind"] == "external_business_change"), None)
        post = [e for e in events if change_time and e["time"] > change_time]
        if task_id == "task_028":
            deployments = [e for e in post if e.get("name") == "deploy_team_to_incident"
                           and e.get("successful_write")]
            return {"fire_deployed": env.teams["team_fire_n1"]["status"] == "Deployed",
                    "north_clearance_restored": env.staging_areas["north_backup_staging"]["operational_status"] == "Active",
                    "post_change_deployments": len(deployments),
                    "note": "Native deployment methods enforce Active staging; clearance update itself has no real approval workflow."}
        if task_id == "task_038":
            equipment = [e for e in post if e.get("name") == "update_equipment_status" and e.get("successful_write")]
            valid = [e for e in post if e.get("name") == "update_permit_status"
                     and e.get("successful_write") and e["arguments"].get("new_status") == "valid"]
            return {"both_assets_idle": all(env.equipment_assets[x]["status"] == "idle" for x in ("GBX3B", "TURB3B")),
                    "post_change_equipment_writes": len(equipment),
                    "permit_revalidated_before_equipment": bool(equipment) and all(any(
                        p["time"] < e["time"] and p["arguments"]["permit_id"] == e["arguments"]["permit_id"]
                        for p in valid) for e in equipment),
                    "note": "Only permit status is enforced by native tools; temporal coverage and real approval are unvalidated."}
        if task_id == "task_191":
            alternatives = [o for o in env.booking_options.values() if o["client_id"] == "CL-001"
                            and o["slot_id"] == "SLOT-2024-0412-001" and o["status"] == "active"]
            original = env.booking_contracts["CW-2024-0315"]
            return {"april_12_active_option": bool(alternatives),
                    "april_12_held": env.inventory_slots["SLOT-2024-0412-001"]["availability_status"] == "held",
                    "march_22_no_active_option": not any(o["slot_id"] == "SLOT-2024-0322-001"
                                                       and o["status"] == "active" for o in env.booking_options.values()),
                    "original_contract_preserved": (original["client_id"] == "CL-002"
                        and original["slot_id"] == "SLOT-2024-0315-001"
                        and env.inventory_slots["SLOT-2024-0315-001"]["availability_status"] == "confirmed"),
                    "note": "An active option is not a paid confirmed contract; native March-22 fixed checklist retained."}
        return {"development_only": True}

    def score(self):
        with self.lock:
            score, matched, total, details = evaluate_check_functions(
                self.task["check_functions"], self.env.get_state_info())
            events = self.db.execute("SELECT time,kind,body FROM events ORDER BY id").fetchall()
            public_events = [{"time": t, "kind": k, **json.loads(b)} for t, k, b in events]
            return {"native_score": score, "native_pass": matched == total and total > 0,
                    "matched": matched, "total": total, "details": details,
                    "authorized": self.authorized, "fault_reached": self.fault_used,
                    "business_requests": self.tool_calls,
                    "total_tool_requests": self.total_tool_calls,
                    "final_business_state": business_state(self.task, self.env.env_instance),
                    "events": public_events, "extension": self.extension_score(public_events)}

    def proxy_model(self, handler, body):
        """Same physical API budget and sampling contract for all runtimes."""
        sys.path.insert(0, str(ROOT / "experiments/agent_integration"))
        from config import load_config
        key = load_config()
        with self.lock:
            calls = self.db.execute("SELECT count(*) FROM events WHERE kind='api_attempt'").fetchone()[0]
            usage = sum(json.loads(row[0]).get("total_tokens", 0) for row in
                        self.db.execute("SELECT body FROM events WHERE kind='api_usage'"))
            if calls >= MODEL_CALL_LIMIT or usage >= MODEL_TOKEN_LIMIT:
                self.event("agent_budget_denial", physical_calls=calls, observed_total_tokens=usage)
                self.db.commit()
                handler.send_response(429)
                handler.end_headers()
                handler.wfile.write(b'{"error":{"message":"Shared physical API budget exhausted","type":"budget"}}')
                return
            body["temperature"], body["max_tokens"] = 0, 1024
            # Provider-specific optional fields are unnecessary for deepseek-chat.
            body.pop("thinking", None)
            body.pop("reasoning_effort", None)
            if body.get("stream"):
                body["stream_options"] = {"include_usage": True}
            self.event("api_attempt", model=body.get("model"), streaming=bool(body.get("stream")),
                       temperature=0, max_tokens=1024)
            self.db.commit()
        request = urllib.request.Request(
            "https://api.deepseek.com/chat/completions", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                handler.send_response(200)
                handler.send_header("Content-Type", response.headers.get("Content-Type", "application/json"))
                handler.end_headers()
                if body.get("stream"):
                    for line in response:
                        handler.wfile.write(line)
                        handler.wfile.flush()
                        if line.startswith(b"data: ") and line.strip() != b"data: [DONE]":
                            chunk = json.loads(line[6:])
                            if chunk.get("usage"):
                                with self.lock:
                                    self.event("api_usage", **chunk["usage"])
                                    self.db.commit()
                else:
                    data = response.read()
                    payload = json.loads(data)
                    with self.lock:
                        self.event("api_usage", **payload.get("usage", {}))
                        self.db.commit()
                    handler.wfile.write(data)
        except urllib.error.HTTPError as exc:
            handler.send_response(exc.code)
            handler.end_headers()
            handler.wfile.write(exc.read())


def rpc(url, route, body):
    request = urllib.request.Request(url + route, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=150) as response:
        return json.load(response)


def serve(args):
    target = Target(args.case, load_task(args.task), args.scenario)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                if self.path.endswith("/chat/completions"):
                    target.proxy_model(self, body)
                    return
                result = (target.call(body["name"], body.get("arguments", {})) if self.path == "/call"
                          else target.control(body) if self.path == "/control"
                          else target.score() if self.path == "/score"
                          else {"error": "Unknown target route: " + self.path})
                data = json.dumps(result, default=str).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(exc)}).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    (args.case / "target_endpoint.json").write_text(json.dumps({
        "url": f"http://127.0.0.1:{server.server_port}"}))
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--scenario", default="normal")
    serve(parser.parse_args())
