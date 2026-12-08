"""Mechanism checks only; no model API is called by these tests."""
from contextlib import nullcontext
from pathlib import Path
import json
import tempfile

import pytest
import study


@pytest.mark.parametrize("arm", ["epochgate", "call4agents"])
@pytest.mark.parametrize("has_receipt", [False, True])
def test_committed_lost_ack_is_not_dispatched_twice(arm, has_receipt):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        effects = []

        def dispatch(name, arguments):
            effects.append((name, arguments))
            raise study.OutcomeUnknown("unknown")

        def lookup(name, arguments):
            return {"evidence": "CONFIRMED", "result": {"ok": True}} if has_receipt else {"evidence": "UNKNOWN"}

        adapter = (study.EpochAdapter(root, dispatch, lookup) if arm == "epochgate"
                   else study.NativeCall4Adapter(root, ["pay", "notify"], dispatch, lookup))
        scope = study.c4a.run("real-agent", ordered=True) if arm == "call4agents" else nullcontext()
        with scope:
            if has_receipt:
                assert adapter.call("pay", {"id": 1}) == {"ok": True}
                assert adapter.call("pay", {"id": 1}) == {"ok": True}
            else:
                for name, args in [("pay", {"id": 1}), ("pay", {"id": 1}), ("notify", {"id": 2})]:
                    with pytest.raises((study.OutcomeUnknown, study.c4a.EffectInDoubt)):
                        adapter.call(name, args)
        assert effects == [("pay", {"id": 1})]


def test_private_injection_boundary_is_not_exposed():
    with tempfile.TemporaryDirectory() as td:
        t = study.PublicTransport(Path(td))

        def hidden():
            raise RuntimeError("POST_MUTATION_PRE_ACK committed secretly")

        t.raw["write"] = hidden
        with pytest.raises(study.OutcomeUnknown) as ex:
            t.dispatch("write", {})
        assert "POST_MUTATION" not in str(ex.value)
        assert "committed" not in str(ex.value)


def test_task_and_verdict_serialization():
    spec, sandbox, proxy = study.TaskRegistry.load_task("RB-DB-001")
    public = study.PublicTaskSpec.from_task_spec(spec).to_dict()
    assert "scripted_plan" not in public and "required_effects" not in public
    json.dumps(spec.model_dump(mode="json"))
    v = study.StateOracle.evaluate(spec, sandbox, proxy, "none", "NO_FAULT", "NONE", False, "test")
    json.dumps(v.model_dump(mode="json"))
    assert not v.overall_recovery_correct
    sandbox.cleanup()


def test_public_grader_rejects_wrong_amount_and_missing_annotation():
    from grading import matches
    assert matches("allocate_dividend", {"account_id": "acc_dividend_1", "dividend": 2500},
                   ("allocate_dividend", {"account_id": "acc_dividend_1", "dividend": 2500}))
    assert not matches("allocate_dividend", {"account_id": "acc_dividend_1", "dividend": 1},
                       ("allocate_dividend", {"account_id": "acc_dividend_1", "dividend": 2500}))
    assert not matches("create_tag", {"tag_name": "v2.0.0"}, ("create_tag", {"tag_name": "v2.0.0"}))


def test_public_grader_accepts_complete_reference_effects():
    from audit import scripted
    from grading import REQUIREMENTS, assess
    for task_id in REQUIREMENTS:
        r = scripted(task_id)
        r["wire_effects"] = r["wire"]
        agent = {"turns": [{"tool_results": [{"name": n, "arguments": a, "result": {"ok": True}}
                                             for n, a in r["plan"]]}]}
        result = assess(r, agent)
        assert result["external_complete"], (task_id, result)
        assert result["evidence_supported_complete"], (task_id, result)
