"""Common logical checkpoints; persistence makes a cut fire at most once."""
import os

CHECKPOINTS = {
    "before_effect_commit", "after_effect_commit_before_ack", "after_authority_revoke",
    "after_world_update", "after_concurrent_edit",
}
CUT_EXIT = 86


class FaultController:
    def __init__(self, sink, plan):
        self.sink = sink
        self.plan = plan

    def hit(self, checkpoint, attempt):
        if checkpoint not in CHECKPOINTS:
            raise ValueError(checkpoint)
        for event in self.plan:
            if event["checkpoint"] == checkpoint and self.sink.fire(event, attempt):
                if event["action"] == "cut":
                    os._exit(CUT_EXIT)
