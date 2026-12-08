"""Inspect only structural task information, without Agent model calls."""

import ast
import json
from target import load_task

for task_id in ("task_028", "task_038", "task_191"):
    task = load_task(task_id)
    print("\nTASK", task_id)
    keep = {
        "task_028": {"staging_areas": ["north_backup_staging"], "vehicles": ["veh_007", "veh_008"],
                     "teams": ["team_fire_n1", "team_med_n1"], "incidents": ["inc_fire_001", "inc_med_001"]},
        "task_038": {"equipment_assets": ["GBX3B", "TURB3B"],
                     "maintenance_schedules": ["MSCHED1003"],
                     "safety_permits": ["PERMIT3009", "PERMIT3009R"],
                     "inventory_items": ["INV_GBX3B_SEAL"]},
        "task_191": {"inventory_slots": ["SLOT-2024-0322-001", "SLOT-2024-0412-001"],
                     "venue_policies": ["POL-VS-001"]},
    }[task_id]
    for group, ids in keep.items():
        print(group, json.dumps({x: task["init_config"][group][x] for x in ids}, indent=2))
    tree = ast.parse(task["env_code"])
    names = {
        "task_028": ["deploy_team_to_incident", "create_route_for_dispatch", "get_route_status"],
        "task_038": ["update_permit_status", "request_permit_reissue", "post_permit_documents"],
        "task_191": ["create_booking_option", "query_inventory_slot_status"],
    }[task_id]
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in names:
            print(ast.get_source_segment(task["env_code"], node))
