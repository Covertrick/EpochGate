"""Worker policies. The supervisor applies the same budgets to every worker."""
import sys

from runtime.effect_sink import EffectSink
from runtime.fault_controller import FaultController


def run(path, arm, attempt):
    sink = EffectSink(path)
    try:
        case = sink.initial()
        proposal = case["proposal"]
        key = proposal["effect_key"]
        payload = proposal["payload"]
        ctrl = FaultController(sink, case["plan"])
        for checkpoint in ("after_authority_revoke", "after_world_update", "after_concurrent_edit"):
            ctrl.hit(checkpoint, attempt)
        world = sink.world()
        checked = arm in {"commit_only", "full"}
        if arm == "full" and attempt > 1:
            prior = sink.applied(key)
            if prior:
                sink.record("decision", attempt, action="recover_receipt", receipt_digest=prior["receipt_digest"])
                return
        if checked and not world["authority"]:
            sink.record("decision", attempt, action="stop", reason="authority")
            return
        expected = None
        if arm == "full":
            if world["protected"]:
                sink.record("decision", attempt, action="stop", reason="protected_target")
                return
            if payload != world["business"] or any(world[f] != case["world"][f]
                                                   for f in ("run_epoch", "resource_version", "sink_version")):
                payload = world["business"]
                sink.record("decision", attempt, action="replan")
            expected = {f: world[f] for f in ("run_epoch", "resource_version", "sink_version", "authority")}
            if not sink.claim(key, payload, attempt):
                sink.record("decision", attempt, action="stop", reason="claim_conflict")
                return
        ctrl.hit("before_effect_commit", attempt)
        status = sink.commit(key=key, payload=payload, attempt=attempt, expected=expected,
                             deduplicate=arm == "full")
        if status in {"applied", "replayed"}:
            ctrl.hit("after_effect_commit_before_ack", attempt)
            sink.record("decision", attempt, action="ack", status=status)
        else:
            sink.record("decision", attempt, action="stop", reason=status)
    finally:
        sink.close()


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], int(sys.argv[3]))


