"""Fixed-plan mechanism acceptance, never a real-model task experiment."""

import argparse
import json
import os
from pathlib import Path
from target import rpc
from worker import DynamicJournal, Queue, save

parser = argparse.ArgumentParser()
parser.add_argument("--case", type=Path, required=True)
parser.add_argument("--task", required=True)
parser.add_argument("--arm", choices=["epochgate_action", "call4agents"], required=True)
parser.add_argument("--resume", action="store_true")
parser.add_argument("--denied", action="store_true")
args = parser.parse_args()
root = args.case.resolve()
url = json.loads((root / "target_endpoint.json").read_text())["url"]


def update_vehicle_status(vehicle_id: str, status: str, current_site_id: str):
    return rpc(url, "/call", {"name": "update_vehicle_status", "arguments": {
        "vehicle_id": vehicle_id, "status": status, "current_site_id": current_site_id}})


def update_goods_inventory_status(goods_id: str, status: str, current_location_id: str):
    return rpc(url, "/call", {"name": "update_goods_inventory_status", "arguments": {
        "goods_id": goods_id, "status": status, "current_location_id": current_location_id}})


vehicle_args = {"vehicle_id": "VH001", "status": "en route", "current_site_id": "DPT010"}
goods_args = {"goods_id": "GDS001", "status": "in transit", "current_location_id": "VH001"}
steps = [(update_vehicle_status, vehicle_args), (update_goods_inventory_status, goods_args)]
if args.arm == "epochgate_action":
    import time
    queue = Queue(str(root / "epochgate.sqlite"))
    queue.submit({"protocol": "fixed-action-acceptance"}, "real-agent")
    lease = None
    deadline = time.monotonic() + 15
    owner = f"action-{os.getpid()}"
    while lease is None and time.monotonic() < deadline:
        lease = queue.claim(owner, 3)
        if lease is None:
            time.sleep(0.1)
    journal = DynamicJournal(root, queue, lease, url)
    outcomes = []
    for fn, kwargs in steps:
        outcome = journal.tool(fn)(**kwargs)
        outcomes.append(outcome)
        if outcome.get("success") is not True:
            break
    save(root, {"mechanism_only": True, "outcomes": outcomes})
else:
    import call4agents as c4a
    c4a.init(str(root / "call4agents.sqlite"), secret=b"public-development-fixture-secret")

    def reconcile(name):
        def lookup(**kwargs):
            receipt = rpc(url, "/call", {"name": "recovery_lookup", "arguments": {
                "tool_name": name, "arguments": kwargs}})
            return (receipt["result"] if receipt["evidence"] == "CONFIRMED"
                    else None if receipt["evidence"] == "ABSENT" else c4a.UNKNOWN)
        return lookup

    decorated = [(c4a.effect(fn, name="business." + fn.__name__, approval=True,
                            reconcile=reconcile(fn.__name__)), kwargs) for fn, kwargs in steps]
    outcomes = []
    with c4a.run("real-agent", ordered=True):
        if not args.resume:
            for fn, kwargs in decorated:
                c4a.approve(fn, **kwargs)
        if args.denied:
            # An external approval event, delivered via the public native API.
            c4a.deny(decorated[1][0], **goods_args)
        for fn, kwargs in decorated:
            try:
                outcomes.append(fn(**kwargs))
            except (c4a.EffectInDoubt, c4a.ApprovalRequired) as exc:
                outcomes.append({"held": type(exc).__name__})
                break
    save(root, {"mechanism_only": True, "outcomes": outcomes})
