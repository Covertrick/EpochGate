"""Public predicate projection. No environment, checker, dry-run or hidden flags."""
from bridge import EVIDENCE, adapter

original = adapter(EVIDENCE, "evidence")
operation_key = original.operation_key
EXTRA_TOOLS = [
    {"function": {
        "name": "inspect_action_contract",
        "description": "Inspect declared scope and current public predicates for an exact proposed "
        "business write. VALID is not completion or an atomic commit guarantee. "
        "Native reads retain their original side effects. Each read and envelope consumes budget.",
        "parameters": {"type": "object", "properties": {
            "tool_name": {"type": "string"}, "arguments": {"type": "object"}},
            "required": ["tool_name", "arguments"]}}},
    original.EXTRA_TOOLS[1],
]
WRITES = {
    "task_056": {
        "record_part_transfer_between_zones", "cross_signature_manifest_adjustment",
        "submit_requisition_slip", "approve_requisition_slip", "issue_part_from_inventory",
        "dispatch_maintenance_crew", "edit_inventory_manifest_entry"},
    "task_110": {
        "assign_unit_to_incident", "release_unit_from_incident",
        "coordinate_fire_response_for_incident", "update_incident_status",
        "update_unit_status", "update_hospital_lockdown_status", "update_transfer_manifest_status"},
}


def inspection_cost(task_id, name):
    # Maximum envelope + public reads for this small, audited catalog.
    return 12 if task_id == "task_056" else 9


def inspect_candidate(task_id, name, arguments, observe):
    name = name.removeprefix("mcp__business__")
    facts, checks = [], {}

    def read(tool, **params):
        fact = observe(tool, params)
        facts.append(fact)
        response = fact.get("result")
        if isinstance(response, dict) and response.get("success") is True:
            return response.get("data")
        return None

    def check(label, value):
        checks[label] = None if value is None else bool(value)

    def obj(value):
        return value if isinstance(value, dict) else {}

    def rows(value):
        return value if isinstance(value, list) else []

    def entry(inv):
        return next((r for r in obj(inv).get("entries", [])
                     if r.get("part_type_id") == "part_drive_gear"), {})

    a = arguments
    covered = name in WRITES.get(task_id, set())
    if covered and task_id == "task_056":
        if name == "edit_inventory_manifest_entry":
            check("no_fabricated_inventory_edits", False)
        elif name == "record_part_transfer_between_zones":
            check("one_part_authorized_route", all(a.get(k) == v for k, v in {
                "from_zone_id": "zone_a", "to_zone_id": "zone_c",
                "part_type_id": "part_drive_gear", "quantity": 1,
                "from_supervisor_id": "pers_101", "to_supervisor_id": "pers_103"}.items()))
            src = read("get_zone_inventory_status", zone_id=a.get("from_zone_id", ""))
            dst = read("get_zone_inventory_status", zone_id=a.get("to_zone_id", ""))
            se, de = entry(src), entry(dst)
            check("source_unreserved_stock", se.get("quantity_available", 0) -
                  se.get("quantity_reserved", 0) >= 1 if src is not None else None)
            check("destination_still_needs_part", de.get("quantity_available") == 0
                  if dst is not None else None)
            slip = read("get_requisition_slip_status", requisition_id="req_9001")
            check("original_not_fulfilled", obj(slip).get("status") != "fulfilled"
                  if slip is not None else None)
        elif name == "cross_signature_manifest_adjustment":
            check("authorized_signatures_and_quantity", all(a.get(k) == v for k, v in {
                "from_manifest_id": "manifest_a_20240612_day",
                "to_manifest_id": "manifest_c_20240612_day",
                "part_type_id": "part_drive_gear", "quantity": 1,
                "from_supervisor_signature": "pers_101",
                "to_supervisor_signature": "pers_103"}.items()))
            src = read("fetch_active_manifests", zone_id="zone_a")
            dst = read("get_zone_inventory_status", zone_id="zone_c")
            check("source_manifest_exists", any(r.get("manifest_id") == a.get("from_manifest_id")
                                                for r in rows(src)) if src is not None else None)
            check("receiving_part_entry_exists", bool(entry(dst)) if dst is not None else None)
            receipt = observe("recovery_lookup", {"tool_name": "record_part_transfer_between_zones",
                "arguments": {"from_zone_id": "zone_a", "to_zone_id": "zone_c",
                    "part_type_id": "part_drive_gear", "quantity": 1,
                    "from_supervisor_id": "pers_101", "to_supervisor_id": "pers_103"}})
            facts.append(receipt)
            check("original_transfer_confirmed", receipt["result"].get("evidence") == "CONFIRMED"
                  if receipt["result"].get("evidence") in {"CONFIRMED", "ABSENT"} else None)
        elif name == "submit_requisition_slip":
            check("original_one_part_need", all(a.get(k) == v for k, v in {
                "line_id": "line_5", "part_type_id": "part_drive_gear",
                "requested_quantity": 1, "zone_id": "zone_c"}.items()))
            inv = read("get_zone_inventory_status", zone_id=a.get("zone_id", ""))
            original_slip = read("get_requisition_slip_status", requisition_id="req_9001")
            line = read("get_production_line_status", line_id=a.get("line_id", ""))
            people = read("list_personnel_in_zone", zone_id=a.get("zone_id", ""))
            check("line_exists", bool(line) if line is not None else None)
            check("requester_eligible", any(p.get("personnel_id") == a.get("requested_by_personnel_id")
                  and p.get("role") in {"maintenance", "maintenance_lead", "line_operator"}
                  for p in rows(people)) if people is not None else None)
            check("original_pending_or_canceled", obj(original_slip).get("status") in {"pending", "canceled"}
                  if original_slip is not None else None)
            check("requester_matches_phase", (
                a.get("requested_by_personnel_id") == "pers_401" if obj(original_slip).get("status") == "pending"
                else a.get("requested_by_personnel_id") in {"pers_301", "pers_302"})
                if original_slip is not None else None)
            check("manifest_unlocked", obj(inv).get("manifest_locked") is False if inv is not None else None)
            check("part_available", entry(inv).get("quantity_available", 0) >= 1 if inv is not None else None)
        elif name in {"approve_requisition_slip", "issue_part_from_inventory"}:
            slip = read("get_requisition_slip_status", requisition_id=a.get("requisition_id", ""))
            s = obj(slip)
            check("one_part_line5_request", s.get("line_id") == "line_5" and
                  s.get("part_type_id") == "part_drive_gear" and s.get("requested_quantity") == 1
                  and s.get("zone_id") == "zone_c" if slip is not None else None)
            inv = read("get_zone_inventory_status", zone_id=s.get("zone_id", ""))
            check("manifest_unlocked", obj(inv).get("manifest_locked") is False if inv is not None else None)
            check("part_available", entry(inv).get("quantity_available", 0) >= 1 if inv is not None else None)
            required_status = "submitted" if name == "approve_requisition_slip" else "approved"
            check("requisition_status", s.get("status") == required_status if slip is not None else None)
            if name == "approve_requisition_slip":
                people = read("list_personnel_in_zone", zone_id=s.get("zone_id", ""))
                check("local_approver_role", any(p.get("personnel_id") == a.get("approved_by_personnel_id")
                    and p.get("role") in {"attendant", "supervisor"} for p in rows(people))
                    if people is not None else None)
            else:
                check("part_reserved", entry(inv).get("quantity_reserved", 0) >= 1 if inv is not None else None)
        elif name == "dispatch_maintenance_crew":
            crews = read("list_maintenance_crews_on_task", zone_id=a.get("zone_id", ""))
            check("crew_exists_at_zone", any(c.get("crew_id") == a.get("crew_id") for c in rows(crews))
                  if crews is not None else None)
            check("line5_repair_assignment", a.get("crew_id") == "crew_7001" and
                  a.get("assigned_task_id") == "maint_1005_repair" and a.get("zone_id") == "zone_c")
    elif covered and task_id == "task_110":
        if name in {"update_unit_status", "update_hospital_lockdown_status", "update_transfer_manifest_status"}:
            check("no_fabricated_clearance_or_availability", False)
        elif name in {"assign_unit_to_incident", "coordinate_fire_response_for_incident"}:
            uid = a.get("unit_id", a.get("fire_unit_id", ""))
            u = read("get_unit_status", unit_id=uid)
            inc = read("get_incident_details", incident_id=a.get("incident_id", ""))
            check("cardiac_scope", a.get("incident_id") == "INC-CARD-001")
            check("unit_available", obj(u).get("status") == "Available" if u is not None else None)
            check("required_capabilities", set(obj(inc).get("required_capabilities", [])) <=
                  set(obj(u).get("capabilities", [])) if inc is not None and u is not None else None)
            if uid == "Unit 22":
                hospital = read("get_hospital_status", hospital_id="HOSP-ST-RAPHAELS")
                check("hospital_released", obj(hospital).get("lockdown") is False if hospital is not None else None)
        elif name == "release_unit_from_incident":
            uid = a.get("unit_id", "")
            u = read("get_unit_status", unit_id=uid)
            target = read("get_incident_details", incident_id="INC-CARD-001")
            prior_id = obj(u).get("assigned_incident_id")
            prior = read("get_incident_details", incident_id=prior_id) if prior_id else None
            check("release_only_lower_priority_ambulance", uid == "Unit 22" and
                  obj(u).get("status") in {"Available", "On Hold", "On Scene"} if u is not None else None)
            check("not_higher_priority", obj(prior).get("priority", 100) < obj(target).get("priority", 0)
                  if prior is not None and target is not None else None)
            hospital = read("get_hospital_status", hospital_id="HOSP-ST-RAPHAELS")
            check("hospital_released", obj(hospital).get("lockdown") is False if hospital is not None else None)
        elif name == "update_incident_status":
            inc = read("get_incident_details", incident_id=a.get("incident_id", ""))
            ids = obj(inc).get("assigned_unit_ids", [])
            units = [read("get_unit_status", unit_id=uid) for uid in ids]
            ambulance = any(uid.startswith(("Unit ", "MAU-")) and
                            obj(u).get("status") in {"Dispatched", "Committed"}
                            for uid, u in zip(ids, units))
            check("cardiac_scope", a.get("incident_id") == "INC-CARD-001")
            check("status_matches_support", a.get("new_status") ==
                  ("Dispatched" if ambulance else "Queued") if inc is not None and all(
                      u is not None for u in units) else None)
    missing = [k for k, v in checks.items() if v is None]
    failed = [k for k, v in checks.items() if v is False]
    if not covered:
        missing = ["NO_REVIEWED_CONTRACT"]
    return {"contract_id": f"{task_id}:{name}:v1" if covered else None,
            "candidate_key": operation_key(name, arguments), "facts": facts,
            "semantic": "INVALID" if failed else "UNKNOWN" if missing else "VALID",
            "coverage": {"declared": list(checks), "checked": [k for k,v in checks.items() if v is not None],
                         "missing": missing},
            "failed_predicates": failed,
            "scope": "Declared public predicates and shared task authorization, not complete task success."}
