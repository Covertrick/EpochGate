"""Frozen, bounded process-kill qualification and optional two-hour workflow."""
import argparse
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

from budget import BudgetClient
from live import compact, fingerprint, Queue
from recovery_process import load, post
from recovery_state import atomic, append

HERE = Path(__file__).resolve().parent
NATIVE = Path("/tmp/epochgate-appworld-pilot-20261204")
SLOTS = ("47", "92", "37", "169", "new_4815c06_2", "new_b6d1f70_2")
CONDITIONS = ("normal", "before_write", "lost_checkout_response", "repeated_kills")
PLANS = {
    "normal": [],
    "before_write": [{"where": "before_dispatch", "tool": "*"}],
    "lost_checkout_response": [{"where": "after_commit", "tool": "amazon.place_order"}],
    "repeated_kills": [{"where": "before_dispatch", "tool": "*"},
                       {"where": "after_commit", "tool": "amazon.add_product_to_cart"},
                       {"where": "after_commit", "tool": "amazon.place_order"}],
    "two_hour": [{"where": "before_dispatch", "tool": "*"},
                 {"where": "after_commit", "tool": "amazon.add_product_to_cart"},
                 {"where": "waiting", "tool": "first_checkout"},
                 {"where": "after_commit", "tool": "amazon.place_order"},
                 {"where": "waiting", "tool": "dependent_stage"}],
}


def cases():
    historical = Path("/tmp/epochgate-obligation-live-20261204")
    episodes = load("/tmp/epochgate-obligation-goal-fix-20261204/episodes.protected.json")
    facts = load("/tmp/epochgate-obligation-public-reads-r2-20261204/public_evidence.protected.json")
    result = {}
    for slot in SLOTS[:4]:
        old = historical / ("boundary_" + slot)
        result[slot] = {"episode": next(e for e in episodes if e["slot"] == slot),
                        "plan": load(old / "plan.protected.json"), "facts": facts[slot],
                        "checkpoint": str(old / "checkpoint"),
                        "checkpoint_sha256": fingerprint(old / "checkpoint"),
                        "prefix": [{"tool": r["tool"], "arguments":
                                    {k: v for k, v in r["arguments"].items() if "token" not in k},
                                    "result": compact(r.get("result"))}
                                   for r in load(old / "prefix.protected.json")]}
        if slot == "169":
            # The old recovery boundary had already filled the cart; begin at
            # native initial state so all three repeated cutpoints are reachable.
            checkpoint = Path("/tmp/epochgate-long-recovery-initial-169/checkpoint")
            result[slot].update(checkpoint=str(checkpoint),
                                checkpoint_sha256=fingerprint(checkpoint), prefix=[])
    for case in load("/tmp/epochgate-feedback-20261207/transfer/cases.protected.json"):
        result[case["episode"]["slot"]] = case
    return result


def broker(client):
    serial = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                with serial:
                    spent = sum(e["usage"]["prompt_tokens"] + e["usage"]["completion_tokens"]
                                for e in client.events if e["kind"] == "response"
                                and e["run_id"] == body["run_id"])
                    count = sum(e["kind"] == "reserve" and e["run_id"] == body["run_id"]
                                for e in client.events)
                    if spent >= 40000 or count >= 20:
                        raise RuntimeError("Persistent per-run model limit reached")
                    result = client.complete(body["prompt"], body["payload"],
                                             run_id=body["run_id"], max_tokens=body["max_tokens"])
                answer = {"result": result}
            except Exception as exc:
                answer = {"error": type(exc).__name__ + ": " + str(exc)}
            data = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def active_cutpoints(condition, plan, completed):
    remaining = [item for item in plan if item["id"] not in completed]
    # After the pre-write cut, both commit cuts can catch their first native
    # effect. Checkout may precede the first addition in an already-filled cart.
    if condition == "repeated_kills" and 0 in completed:
        return remaining
    return remaining[:1]


def expired_worker_lease(root, result, pid):
    if result.get("stop") != "lease_lost" or result.get("pid") != pid:
        return None
    with Queue(root / "ledger.sqlite").transaction(write=False) as db:
        row = db.execute("SELECT owner,epoch,deadline,status FROM jobs WHERE id='continuation'").fetchone()
        if (row and row["status"] == "running" and row["owner"] == result["owner"]
                and row["epoch"] == result["epoch"] and row["deadline"] <= result["finished_at"]):
            return dict(row)
    return None


def run_case(session, case, slot, condition, broker_url, *, label="qualification",
             soak_seconds=7200, lease_ttl=300, pause_for_expiry=False):
    run_id = f"{label}_{slot}_{condition}"
    root = session / run_id
    root.mkdir()
    case = copy.deepcopy(case)
    case.update(run_id=run_id, experiment=session.name + "_" + run_id,
                native_root=str(NATIVE), broker=broker_url, condition=condition,
                lease_ttl=lease_ttl, pause_for_expiry=pause_for_expiry)
    start = time.time()
    if condition == "two_hour":
        case["release_times"] = [start + soak_seconds / 2, start + soak_seconds]
    atomic(root / "case.protected.json", case)
    plan = copy.deepcopy(PLANS[condition])
    for i, cut in enumerate(plan):
        cut["id"] = i
    completed_cuts = set()

    def arm():
        atomic(root / "cut_setting.json", {"cuts": active_cutpoints(condition, plan, completed_cuts)})

    arm()
    logs, children = [], []

    def launch(role):
        log = (root / (role + f"_{len(children)}.log")).open("w")
        logs.append(log)
        proc = subprocess.Popen([sys.executable, str(HERE / "recovery_process.py"),
                                 role, "--root", str(root)], stdout=log, stderr=subprocess.STDOUT)
        children.append(proc)
        return proc

    kills, starts, takeovers = [], [], []
    paused = resumed = None
    provider = launch("provider")
    worker = None
    try:
        deadline = time.time() + 90
        while not (root / "provider_ready.json").exists():
            if provider.poll() is not None:
                raise RuntimeError("Native provider exited during initialization")
            if time.time() > deadline:
                raise RuntimeError("Native provider startup timed out")
            time.sleep(0.1)
        worker = launch("worker")
        starts.append(worker.pid)
        elapsed_ceiling = time.monotonic() + (soak_seconds + 1200 if condition == "two_hour" else 1200)
        while True:
            if time.monotonic() > elapsed_ceiling:
                raise RuntimeError("Run elapsed-time ceiling reached")
            if provider.poll() is not None:
                raise RuntimeError("Native provider exited")
            code = worker.poll()
            if code is not None:
                # Results are per PID: an earlier exit cannot be mistaken for
                # success or failure of its replacement.
                attempt_result = root / f"worker_result_{worker.pid}.json"
                if not attempt_result.exists():
                    raise RuntimeError(f"Worker exited without a durable result (exit {code})")
                result = load(attempt_result)
                expired = expired_worker_lease(root, result, worker.pid)
                if not expired or len(takeovers) >= 2:
                    break
                old_pid = worker.pid
                worker = launch("worker")
                starts.append(worker.pid)
                event = {"kind": "expired_lease_takeover", "old_pid": old_pid,
                         "new_pid": worker.pid, "old_exit_code": code,
                         "owner_epoch": expired["epoch"], "expired_deadline": expired["deadline"],
                         "observed_exit_at": result["finished_at"], "provider_pid": provider.pid}
                takeovers.append(event)
                append(root / "takeovers.jsonl", event)
                continue
            cut = next((item for item in active_cutpoints(condition, plan, completed_cuts)
                        if (root / f"cut_{item['id']}.json").exists()), None)
            if cut is not None:
                index = cut["id"]
                marker = root / f"cut_{index}.json"
                proof = load(marker)
                assert proof["where"] == cut["where"]
                killed = worker.pid
                worker.send_signal(signal.SIGKILL)
                code = worker.wait(timeout=10)
                assert code == -signal.SIGKILL
                assert provider.poll() is None
                # Only a proven-dead owner can be force-expired in this local
                # controller. No claim of remote stale-writer fencing is made.
                q = Queue(root / "ledger.sqlite")
                with q.transaction() as db:
                    db.execute("UPDATE jobs SET deadline=0 WHERE status='running'")
                event = {"index": index, "cut": proof, "killed_pid": killed,
                         "exit_code": code, "provider_pid": provider.pid,
                         "provider_alive": True, "time": time.time()}
                kills.append(event)
                append(root / "kill_evidence.jsonl", event)
                completed_cuts.add(index)
                arm()
                atomic(root / f"release_{index}.json", {"released_after_death": killed})
                worker = launch("worker")
                starts.append(worker.pid)
            # After the fifth scripted kill, pause the replacement during the
            # dependent wait. The wall clock advances; no deadline is forced.
            if pause_for_expiry and condition == "two_hour" and len(kills) == len(plan):
                if paused is None:
                    waits_path = root / "waits.jsonl"
                    if waits_path.exists():
                        # Ignore a possibly still-being-written last record.
                        records = [json.loads(line) for line in
                                   waits_path.read_text().split("\n")[:-1]]
                        if any(w["kind"] == "start" and w["label"] == "dependent_stage"
                               and w["pid"] == worker.pid for w in records):
                            worker.send_signal(signal.SIGSTOP)
                            paused = {"pid": worker.pid, "monotonic": time.monotonic()}
                            append(root / "lease_pause.jsonl", {"kind": "sigstop", "pid": worker.pid,
                                                               "lease_ttl": lease_ttl})
                elif resumed is None and time.monotonic() - paused["monotonic"] >= lease_ttl + 0.5:
                    assert worker.pid == paused["pid"]
                    worker.send_signal(signal.SIGCONT)
                    resumed = time.monotonic() - paused["monotonic"]
                    append(root / "lease_pause.jsonl", {"kind": "sigcont", "pid": worker.pid,
                                                       "seconds": resumed})
            time.sleep(0.1 if len(kills) < len(plan) or paused and resumed is None else 0.5)
        atomic(root / "worker_result.json", result)
        score = post(load(root / "provider_ready.json")["url"], {"action": "score"})
        result.update(native_success=score["success"], passed_tests=len(score["passes"]),
                      num_tests=score["num_tests"])
    except Exception as exc:
        result = {"stop": "controller_error", "native_success": False, "error": str(exc)}
    finally:
        for proc in children:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
        for log in logs:
            log.close()
    result.update(run_id=run_id, slot=slot, task_id=case["episode"]["task_id"],
                  condition=condition, experiment=case["experiment"], label=label,
                  start=start, finish=time.time(), seconds=time.time()-start,
                  planned_kills=len(plan), actual_kills=len(kills),
                  fault_exposure_complete=len(kills) == len(plan),
                  planned_expiries=int(pause_for_expiry), actual_expiry_takeovers=len(takeovers),
                  expiry_exposure_complete=(not pause_for_expiry or bool(
                      paused and resumed and any(e["old_pid"] == paused["pid"] for e in takeovers))),
                  worker_pause_seconds=resumed,
                  worker_pids=starts, provider_pid=provider.pid)
    atomic(root / "result.json", result)
    print(json.dumps(result), flush=True)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--session", type=Path, required=True)
    p.add_argument("--mode", choices=["pilot", "batch", "soak", "all", "followup"], required=True)
    p.add_argument("--cap", type=float, default=3)
    p.add_argument("--soak-seconds", type=int, default=7200)
    args = p.parse_args()
    session = args.session.resolve()
    session.mkdir(exist_ok=True, parents=True)
    selected = cases()
    frozen = session / "frozen"
    frozen.mkdir(exist_ok=True)
    hashes = {}
    for name in ("live.py", "budget.py", "recovery_state.py", "recovery_process.py",
                 "recovery_experiment.py"):
        body = (HERE / name).read_bytes()
        path = frozen / name
        if path.exists():
            assert path.read_bytes() == body, "Frozen code changed; use a new session"
        else:
            path.write_bytes(body)
        hashes[name] = hashlib.sha256(body).hexdigest()
    runtime = HERE.parents[1] / "packages/runtime/src/epochgate_runtime"
    for source in sorted(runtime.glob("*.py")):
        name = "runtime/" + source.name
        body = source.read_bytes()
        target = frozen / name
        target.parent.mkdir(exist_ok=True)
        if target.exists():
            assert target.read_bytes() == body
        else:
            target.write_bytes(body)
        hashes[name] = hashlib.sha256(body).hexdigest()
    atomic(session / "source_hashes.json", hashes)
    atomic(session / "protocol.json", {
        "mode": args.mode, "slots": list(SLOTS), "conditions": CONDITIONS,
        "planned_batch_executions": 24 if args.mode in ("batch", "all") else 0, "cutpoints": PLANS,
        "followup_cases": ["47:repeated_kills", "new_4815c06_2:two_hour"] if args.mode == "followup" else [],
        "followup_lease_ttl_seconds": 300 if args.mode == "followup" else None,
        "expiry_injection": ("SIGSTOP during dependent wait, SIGCONT after actual lease expiry"
                             if args.mode == "followup" else None),
        "cap_cny": args.cap, "model_turns": 20, "candidate_tools": 30,
        "soak_seconds": args.soak_seconds, "model_token_threshold": 40000,
        "limits": ["Previously exposed tasks; host-reviewed contracts.",
                   "Native AppWorld shopping simulator, single writer, local replacement worker.",
                   "Provider process survives; no provider, machine or network-partition failure.",
                   "Two-hour workflow has declared external release timers, not two hours of reasoning.",
                   "No comparison arm, automatic planning novelty or general long-task claim."]})
    client = BudgetClient(session / "model", cap=args.cap)
    if not (session / "balance_before.json").exists():
        atomic(session / "balance_before.json", client.balance())
    server, url = broker(client)
    results, threads = [], []
    if args.mode in ("soak", "all", "followup"):
        def long_run():
            results.append(run_case(session, selected["new_4815c06_2"], "new_4815c06_2",
                                    "two_hour", url, soak_seconds=args.soak_seconds,
                                    pause_for_expiry=args.mode == "followup"))
        t = threading.Thread(target=long_run)
        t.start()
        threads.append(t)
    if args.mode == "pilot":
        results.append(run_case(session, selected["169"], "169", "lost_checkout_response",
                                url, label="pilot"))
    if args.mode == "followup":
        results.append(run_case(session, selected["47"], "47", "repeated_kills", url))
    if args.mode in ("batch", "all"):
        for condition in CONDITIONS:
            for slot in SLOTS:
                row = run_case(session, selected[slot], slot, condition, url)
                results.append(row)
                atomic(session / "batch_progress.json", results)
    for thread in threads:
        thread.join()
    atomic(session / "results.json", results)
    atomic(session / "balance_after.json", client.balance())
    atomic(session / "budget_status.json", {"used_cny_bound": client.used,
                                           "pending_cny_bound": client.pending, "cap": args.cap})
    server.shutdown()


if __name__ == "__main__":
    main()
