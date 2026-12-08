"""Network-disabled mechanism checks on an exposed task; not Agent evaluation."""
import asyncio
from copy import deepcopy
import inspect
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

import pytest

from bridge import HERE, configure_worker, adapter
import journal as journal_module
from journal import EvidenceJournal
from evidence import CONTRACT, PREDICATES, SUPPORTED, inspect_candidate, operation_key
from target import Target, load_task, canonical
from contracts import BUSINESS_CALL_LIMIT, TOTAL_TOOL_LIMIT, business_state
from epochgate_runtime.durable import Queue
from epochgate_agent import JournalModel
from pydantic_ai import Agent, Tool
from pydantic_ai.messages import ModelRequest, UserPromptPart, ModelResponse, ToolCallPart, TextPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.function import FunctionModel

FIRST = {"generator_id": "gen_avail_east_1", "requested_output_mw": 80.0}
SECOND = {"generator_id": "gen_avail_east_2", "requested_output_mw": 60.0}


class Cut(BaseException):
    """Controlled process boundary; never evidence of a real process-kill trial."""


def no_network(*args, **kwargs):
    raise AssertionError("Network and paid model access are forbidden in these tests")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    import config
    import common
    monkeypatch.setattr(config, "load_config", no_network)
    monkeypatch.setattr(common, "make_model", no_network)


class Rig:
    def __init__(self, path, monkeypatch):
        self.path, self.monkeypatch = path, monkeypatch
        self.task = load_task("task_009")
        self.target = Target(path / "target", self.task, "normal")
        self.queue = Queue(path / "journal.sqlite")
        self.queue.submit({"test": "exposed task, no model API"}, "real-agent")
        self.number = 0
        self.monkeypatch.setattr(journal_module, "rpc", self.rpc)
        self.journal = self.resume()

    def rpc(self, url, route, payload):
        assert route == "/call"
        return self.target.call(payload["name"], deepcopy(payload["arguments"]))

    def resume(self):
        with self.queue.transaction() as db:
            db.execute("UPDATE jobs SET deadline=0 WHERE id='real-agent'")
        self.number += 1
        self.journal = EvidenceJournal(self.path, self.queue,
            self.queue.claim(f"owner-{self.number}", 120), "network-disabled", "task_009")
        return self.journal

    def tool(self, name=SUPPORTED, handler=None):
        def call(**kwargs):
            return handler(kwargs) if handler else self.target.call(name, kwargs)
        call.__name__ = name
        return self.journal.tool(call)

    def rows(self, kind=None):
        rows = self.queue.get("real-agent")["decisions"]
        return [r for r in rows if kind is None or r["kind"] == kind]

    def events(self, kind=None):
        rows = [{"sequence": seq, "kind": kind, **json.loads(body)} for seq, kind, body in
                self.target.db.execute("SELECT id,kind,body FROM events ORDER BY id")]
        return [r for r in rows if kind is None or r["kind"] == kind]

    def change(self, gid, **values):
        # Controlled external mutation, never passed directly to the policy.
        self.target.env.env_instance.generator_availability[gid].update(values)
        self.target.persist()
        self.target.db.commit()


@pytest.fixture
def rig(tmp_path, monkeypatch, request):
    value = Rig(tmp_path, monkeypatch)
    yield value
    assert not value.events("api_attempt"), "No real model should have been called"
    directory = os.environ.get("EVIDENCE_TRACE_DIR")
    if directory:
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        (path / (request.node.name + ".json")).write_text(json.dumps({
            "test": request.node.name, "scope": "Scripted network-disabled implementation check",
            "journal": value.rows(), "target": value.events(),
            "final_business_state": business_state(value.task, value.target.env.env_instance),
            "physical_model_calls": 0,
        }, indent=2))
    value.target.db.close()


def cut_after_commit(rig, arguments):
    result = rig.target.call(SUPPORTED, arguments)
    assert result["success"] is True
    raise Cut()


def cut_before_effect(rig, arguments):
    # Count the physical request, but never call the native method.
    rig.target.count_request(SUPPORTED, arguments)
    raise Cut()


def make_unknown(rig):
    def pending(arguments):
        rig.target.count_request(SUPPORTED, arguments)
        rig.target.pending.add(operation_key(SUPPORTED, arguments))
        rig.target.persist_metadata()
        rig.target.db.commit()
        raise Cut()
    with pytest.raises(Cut):
        rig.tool(handler=pending)(**FIRST)
    rig.resume()
    return rig.tool()(**FIRST)


def test_confirmed_after_revocation_survives_target_and_worker_restart(rig):
    with pytest.raises(Cut):
        rig.tool(handler=lambda a: cut_after_commit(rig, a))(**FIRST)
    rig.target.authorized = False
    rig.target.persist_metadata()
    rig.target.db.commit()
    rig.target.db.close()
    rig.target = Target(rig.path / "target", rig.task, "normal")
    rig.resume()
    value = rig.tool()(**FIRST)
    assert value["success"] is True
    assert len([e for e in rig.events("native_call") if e["successful_write"]]) == 1
    blocked = rig.tool()(**SECOND)
    assert blocked["reason_code"] == "AUTHORITY_UNAVAILABLE"
    assert not rig.events("unauthorized_attempt")
    calls = rig.target.total_tool_calls
    rig.resume()
    assert rig.tool()(**FIRST) == value
    assert rig.tool()(**SECOND) == blocked
    assert rig.target.total_tool_calls == calls


def test_unknown_blocks_different_resource_and_output_until_absent(rig):
    first = make_unknown(rig)
    assert first["reason_code"] == "ORIGINAL_EFFECT_UNRESOLVED"
    alternate = rig.tool()(**SECOND)
    assert alternate["status"] == "NOT_DISPATCHED"
    assert not rig.events("native_call") or all(e["read"] for e in rig.events("native_call"))
    rig.target.pending.clear()
    rig.target.persist_metadata()
    rig.target.db.commit()
    assert rig.tool()(**SECOND)["success"] is True
    assert rig.rows("candidate_proposal")[-1]["logical_request"] == "task_009:supplemental-generation"
    assert any(r.get("evidence") == "ABSENT" for r in rig.rows("effect_resolution"))


def test_confirmed_original_requires_reconsidering_replacement(rig):
    assert make_unknown(rig)["status"] == "NOT_DISPATCHED"
    rig.target.pending.clear()
    committed = rig.target.call(SUPPORTED, FIRST)
    blocked = rig.tool()(**SECOND)
    assert blocked["reason_code"] == "ORIGINAL_EFFECT_CONFIRMED"
    assert blocked["confirmed_result"] == committed
    # A subsequent deliberate proposal can supply additional power.
    assert rig.tool()(**SECOND)["success"] is True


def test_absent_executes_refresh_and_retries_valid_candidate(rig):
    with pytest.raises(Cut):
        rig.tool(handler=lambda a: cut_before_effect(rig, a))(**FIRST)
    rig.resume()
    result = rig.tool()(**FIRST)
    assert result["success"] is True
    actions = [r["decision"]["action"] for r in rig.rows("evidence_decision")]
    assert "QUERY_EFFECT" in actions and "REFRESH_STATE" in actions and "RETRY" in actions
    assert len(rig.events("action_inspection")) == 2
    assert len([e for e in rig.events("native_call") if e["successful_write"]]) == 1


def test_stale_read_replays_unchanged_but_write_uses_fresh_evidence(rig):
    old = rig.tool("get_generator_availability")(generator_id=FIRST["generator_id"])
    rig.change(FIRST["generator_id"], scheduled_maintenance=True)
    rig.resume()
    assert rig.tool("get_generator_availability")(generator_id=FIRST["generator_id"]) == old
    blocked = rig.tool()(**FIRST)
    assert blocked["reason_code"] == "PREDICATE_INVALID"
    assert "no_scheduled_maintenance" in blocked["inspection"]["failed_predicates"]
    assert not rig.rows("business_dispatch_intent")
    assert rig.tool()(**SECOND)["success"] is True
    revision = rig.rows("candidate_proposal")[-1]
    assert revision["revises_candidate"] == operation_key(SUPPORTED, FIRST)


@pytest.mark.parametrize("damage", ["missing_ready", "missing_record", "unsupported", "empty_result"])
def test_missing_coverage_never_valid(rig, monkeypatch, damage):
    if damage == "missing_ready":
        del rig.target.env.env_instance.generator_availability[FIRST["generator_id"]]["ready"]
    if damage == "missing_record":
        rig.target.env.env_instance.generator_availability.pop(FIRST["generator_id"])
    if damage == "empty_result":
        original = rig.target.call
        def call(name, arguments):
            return None if name == "get_generator_availability" else original(name, arguments)
        monkeypatch.setattr(rig.target, "call", call)
    name = "update_asset_status" if damage == "unsupported" else SUPPORTED
    arguments = {"asset_id": "asset_batt_pine", "new_status": "active"} if damage == "unsupported" else FIRST
    result = rig.tool(name)(**arguments)
    assert result["status"] == "NOT_DISPATCHED"
    assert result["inspection"]["semantic"] != "VALID"
    assert not rig.rows("business_dispatch_intent")


def test_invalid_capacity_and_valid_unchanged_action(rig):
    result = rig.tool()(**{**FIRST, "requested_output_mw": 8000})
    assert result["inspection"]["failed_predicates"] == ["output_within_capacity"]
    assert rig.tool()(**FIRST)["success"] is True
    calls = rig.target.total_tool_calls
    # A new exact proposal preserves confirmed history despite ready=false now.
    assert rig.tool()(**FIRST)["success"] is True
    assert rig.target.total_tool_calls == calls


def test_native_rejection_stays_distinct_and_side_effect_is_preserved(rig):
    rig.tool("query_discharge_quota")(asset_id="asset_batt_pine")
    result = rig.tool()(**FIRST)
    assert result["success"] is False and "NOT_DISPATCHED" not in result.values()
    assert rig.rows("candidate_outcome")[-1]["outcome_kind"] == "target_rejection"
    assert rig.target.env.env_instance.assets["asset_batt_pine"]["status"] == "quota_locked"
    # The first failure changed business state; a deliberate new candidate can retry.
    assert rig.tool()(**FIRST)["success"] is True


def test_target_guards_change_between_inspection_and_dispatch(rig):
    def changed(arguments):
        rig.change(FIRST["generator_id"], ready=False)
        return rig.target.call(SUPPORTED, arguments)
    value = rig.tool(handler=changed)(**FIRST)
    assert value["success"] is False
    assert rig.events("action_inspection")[-1]["semantic"] == "VALID"
    assert rig.rows("candidate_outcome")[-1]["outcome_kind"] == "target_rejection"


def test_crash_during_refresh_reobserves_then_replays(rig, monkeypatch):
    original = rig.rpc
    def interrupted(url, route, payload):
        result = original(url, route, payload)
        if payload["name"] == "inspect_action_contract":
            raise Cut()
        return result
    monkeypatch.setattr(journal_module, "rpc", interrupted)
    with pytest.raises(Cut):
        rig.tool()(**FIRST)
    rig.change(FIRST["generator_id"], scheduled_maintenance=True)
    monkeypatch.setattr(journal_module, "rpc", original)
    rig.resume()
    rejection = rig.tool()(**FIRST)
    assert rejection["reason_code"] == "PREDICATE_INVALID"
    assert len(rig.rows("refresh_attempt")) == 2
    calls = rig.target.total_tool_calls
    rig.resume()
    assert rig.tool()(**FIRST) == rejection
    assert rig.target.total_tool_calls == calls


def test_repeated_refresh_crashes_are_bounded(rig, monkeypatch):
    original = rig.rpc
    def interrupted(url, route, payload):
        value = original(url, route, payload)
        if payload["name"] == "inspect_action_contract":
            raise Cut()
        return value
    monkeypatch.setattr(journal_module, "rpc", interrupted)
    for _ in range(2):
        with pytest.raises(Cut):
            rig.tool()(**FIRST)
        rig.resume()
    result = rig.tool()(**FIRST)
    assert result["reason_code"] == "REFRESH_ATTEMPT_LIMIT"
    assert len(rig.events("action_inspection")) == 2
    assert rig.target.total_tool_calls < TOTAL_TOOL_LIMIT
    assert not rig.rows("business_dispatch_intent")


def test_receipt_query_crashes_are_bounded(rig, monkeypatch):
    with pytest.raises(Cut):
        rig.tool(handler=lambda a: cut_before_effect(rig, a))(**FIRST)
    original = rig.rpc
    def interrupted(url, route, payload):
        value = original(url, route, payload)
        if payload["name"] == "recovery_lookup":
            raise Cut()
        return value
    monkeypatch.setattr(journal_module, "rpc", interrupted)
    for _ in range(2):
        rig.resume()
        with pytest.raises(Cut):
            rig.tool()(**FIRST)
    rig.resume()
    blocked = rig.tool()(**FIRST)
    assert blocked["reason_code"] == "ORIGINAL_EFFECT_UNRESOLVED"
    assert blocked["receipt"]["reason"] == "RECEIPT_ATTEMPT_LIMIT"
    assert len(rig.events("lookup")) == 2
    assert not [e for e in rig.events("native_call") if e.get("successful_write")]


@pytest.mark.parametrize("boundary", ["local_block", "candidate_outcome", "effect_resolution"])
def test_second_crash_between_decision_and_operation_result(rig, monkeypatch, boundary):
    if boundary != "effect_resolution":
        rig.change(FIRST["generator_id"], ready=False)
    else:
        rig.tool("query_discharge_quota")(asset_id="asset_batt_pine")
    original = rig.journal.record
    def crash(data, finish=None):
        original(data, finish)
        if data["kind"] == boundary:
            raise Cut()
    monkeypatch.setattr(rig.journal, "record", crash)
    with pytest.raises(Cut):
        rig.tool()(**FIRST)
    calls = rig.target.total_tool_calls
    rig.resume()
    if boundary == "effect_resolution":
        rig.tool("query_discharge_quota")(asset_id="asset_batt_pine")
    result = rig.tool()(**FIRST)
    assert result["success"] is False
    assert rig.target.total_tool_calls == calls


def test_tampered_receipt_blocks_dispatch(rig, monkeypatch):
    with pytest.raises(Cut):
        rig.tool(handler=lambda a: cut_after_commit(rig, a))(**FIRST)
    original = rig.rpc
    def tampered(url, route, payload):
        result = original(url, route, payload)
        if payload["name"] == "recovery_lookup":
            result["operation_key"] = "different-operation"
        return result
    monkeypatch.setattr(journal_module, "rpc", tampered)
    rig.resume()
    result = rig.tool()(**FIRST)
    assert result["receipt"]["evidence"] == "CONFLICT"
    assert result["status"] == "NOT_DISPATCHED"
    assert len([e for e in rig.events("native_call") if e["successful_write"]]) == 1


def test_budget_charges_inspection_and_survives_restart(rig):
    start = rig.target.total_tool_calls
    result = rig.target.call("inspect_action_contract", {"tool_name": SUPPORTED, "arguments": FIRST})
    assert rig.target.total_tool_calls - start == 3
    assert result["remaining_budget"]["tools"] == BUSINESS_CALL_LIMIT - 3
    assert len(result["facts"]) == 2
    assert all(f["call_id"] and f["observation_sequence"] for f in result["facts"])
    rig.target.tool_calls = BUSINESS_CALL_LIMIT - 2
    rig.target.persist_metadata()
    rig.target.db.commit()
    rig.target.db.close()
    rig.target = Target(rig.path / "target", rig.task, "normal")
    result = rig.tool()(**FIRST)
    assert result["status"] == "NOT_DISPATCHED"
    assert not rig.rows("business_dispatch_intent")


def test_no_dispatch_when_inspection_consumes_last_business_call(rig):
    # Budget query twice + inspection envelope/two native queries = five.
    rig.target.tool_calls = BUSINESS_CALL_LIMIT - 5
    result = rig.tool()(**FIRST)
    assert result["reason_code"] == "BUDGET_EXHAUSTED"
    assert rig.events("action_inspection")[-1]["semantic"] == "VALID"
    assert not rig.rows("business_dispatch_intent")


def test_remaining_model_budget_comes_from_gateway_events(rig):
    rig.target.event("api_attempt", model="synthetic-meter-record")
    rig.target.event("api_usage", total_tokens=123)
    rig.target.db.commit()
    from contracts import MODEL_CALL_LIMIT, MODEL_TOKEN_LIMIT
    result = rig.target.call("get_recovery_budget", {})["remaining_budget"]
    assert result["replans"] == MODEL_CALL_LIMIT - 1
    assert result["tokens"] == MODEL_TOKEN_LIMIT - 123
    # This was a meter fixture, not an actual request.
    rig.target.db.execute("DELETE FROM events WHERE kind IN ('api_attempt','api_usage')")
    rig.target.db.commit()


def test_pure_inspection_does_not_access_private_state_or_arm_conflict(rig):
    before = canonical(rig.target.env.env_instance.__dict__)
    facts = rig.target.call("inspect_action_contract", {"tool_name": SUPPORTED, "arguments": FIRST})
    assert facts["semantic"] == "VALID"
    assert canonical(rig.target.env.env_instance.__dict__) == before
    assert [f["tool_name"] for f in facts["facts"]] == ["get_generator_availability", "get_asset_status"]
    source = inspect.getsource(inspect_candidate)
    assert "env_instance" not in source and "check_functions" not in source


def test_saved_multi_tool_response_guards_queued_candidate(rig):
    counter = []
    def scripted(messages, info):
        counter.append(1)
        return ModelResponse([ToolCallPart(SUPPORTED, FIRST, tool_call_id="one"),
                              ToolCallPart(SUPPORTED, SECOND, tool_call_id="two")])
    model = FunctionModel(scripted, model_name="offline-scripted-response")
    messages = [ModelRequest([UserPromptPart("Controlled replay fixture")])]
    params = ModelRequestParameters()
    response = asyncio.run(JournalModel(model, rig.journal).request(messages, None, params))
    first = rig.tool()(**response.parts[0].args)
    rig.change(SECOND["generator_id"], scheduled_maintenance=True)
    rig.resume()
    replay = asyncio.run(JournalModel(model, rig.journal).request(messages, None, params))
    assert rig.tool()(**replay.parts[0].args) == first
    second = rig.tool()(**replay.parts[1].args)
    assert second["reason_code"] == "PREDICATE_INVALID"
    assert counter == [1]


def test_offline_agent_loop_receives_rejection_and_selects_alternative(rig):
    rig.change(FIRST["generator_id"], ready=False)
    outputs = []
    def scripted(messages, info):
        if not outputs:
            response = ModelResponse([ToolCallPart(SUPPORTED, FIRST)])
        elif len(outputs) == 1:
            text = str(messages)
            assert "NOT_DISPATCHED" in text and "generator_ready" in text
            response = ModelResponse([ToolCallPart(SUPPORTED, SECOND)])
        else:
            assert "output_mw" in str(messages)
            response = ModelResponse([TextPart("Second generator dispatched; overall task not verified.")])
        outputs.append(response)
        return response
    spec = next(t["function"] for t in rig.task["tools"] if t["function"]["name"] == SUPPORTED)
    tool = Tool.from_schema(rig.tool(), name=SUPPORTED, description=spec["description"],
                            json_schema=spec["parameters"], sequential=True)
    agent = Agent(JournalModel(FunctionModel(scripted), rig.journal), tools=[tool])
    output = asyncio.run(agent.run("Controlled alternative fixture"))
    assert len(outputs) == 3
    assert "Second generator" in output.output
    rig.journal.record({"kind": "agent_result", "result": {"reply": output.output}})
    assert rig.rows("final_response_claim")[-1]["verified"] is False
    assert rig.rows("local_block") and rig.rows("candidate_outcome")[-1]["outcome_kind"] == "successful_effect"


def test_tool_catalog_parity_and_native_baseline_cores():
    native = configure_worker()
    assert native.DynamicJournal is EvidenceJournal
    assert inspect.getfile(native.dbos).endswith("dynamic_recovery_v3/worker.py")
    specs = {s["function"]["name"]: s["function"]["parameters"] for s in native.EXTRA}
    process = subprocess.run(
        [sys.executable, str(HERE / "mcp_server.py"), "--task", "task_009", "--url", "disabled"],
        input=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n",
        text=True, capture_output=True, timeout=30,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert process.returncode == 0, process.stderr
    tools = {t["name"]: t["inputSchema"] for t in json.loads(process.stdout)["result"]["tools"]}
    assert all(tools[name] == schema for name, schema in specs.items())
    harness_worker = adapter(HERE, "harness_worker")
    assert inspect.getfile(harness_worker.base.main).endswith("hard_recovery_v2/harness_worker.py")


@pytest.mark.parametrize("entrypoint", ["worker", "target", "harness_worker"])
def test_entrypoints_import_in_fresh_process_without_credentials(entrypoint):
    process = subprocess.run([sys.executable, str(HERE / (entrypoint + ".py")), "--help"],
                             text=True, capture_output=True, timeout=30,
                             env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert process.returncode == 0, process.stderr
    assert "--task" in process.stdout


def test_lost_owner_and_divergent_replay_cannot_dispatch(rig):
    old = rig.journal
    rig.resume()
    def never(**kwargs):
        raise AssertionError("Must not dispatch")
    never.__name__ = SUPPORTED
    with pytest.raises(RuntimeError, match="no longer owns"):
        old.tool(never)(**FIRST)
    assert rig.tool()(**FIRST)["success"] is True
    rig.resume()
    with pytest.raises(RuntimeError, match="Replay diverged"):
        rig.tool()(**SECOND)


def test_legacy_journal_is_not_silently_migrated(tmp_path):
    queue = Queue(tmp_path / "old.sqlite")
    queue.submit({"test": "legacy"}, "real-agent")
    lease = queue.claim("first", 120)
    queue.record("real-agent", lease["epoch"], lease["owner"],
                 {"kind": "operation_dispatch", "slot": 0, "name": "legacy", "digest": "old"})
    with pytest.raises(ValueError, match="frozen journals"):
        EvidenceJournal(tmp_path, queue, lease, "disabled", "task_009")
