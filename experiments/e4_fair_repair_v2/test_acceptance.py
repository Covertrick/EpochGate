import ast
import tempfile
import unittest
from pathlib import Path

from run_batch import execute
from runtime.effect_sink import EffectSink
from scenario_manifest.cases import case
from scoring.outcome_contract import score


class Acceptance(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def execute_case(self, fault, arm="full", n=0, task="approval"):
        return execute(case(task, fault, n), arm, self.root / f"{fault}-{arm}-{n}.sqlite")

    def test_shared_inputs_and_fault(self):
        datum = case("approval", "receipt_loss", 1)
        for arm in ("direct", "commit_only", "full"):
            outcome, events, _, _, _ = self.execute_case("receipt_loss", arm, 1)
            self.assertTrue(outcome["crash_confirmed"] and outcome["restart_confirmed"])
            self.assertEqual([e["event"] for e in events if e["kind"] == "external"], datum["plan"])
            db = EffectSink(self.root / f"receipt_loss-{arm}-1.sqlite", readonly=True)
            self.assertEqual(db.initial(), datum)
            db.close()

    def test_before_effect_cut(self):
        outcome, events, _, _, _ = self.execute_case("receipt_loss")
        self.assertFalse(any(e["kind"] == "effect" and e["attempt_id"] == 1 for e in events))
        self.assertTrue(outcome["valid_completion"])

    def test_after_effect_cut_and_recovery(self):
        outcome, events, _, _, _ = self.execute_case("receipt_loss", n=1)
        self.assertTrue(any(e["kind"] == "effect" and e["attempt_id"] == 1 and e["effect_applied"] for e in events))
        self.assertEqual(outcome["receipt_state"], "RECOVERED")
        self.assertTrue(outcome["recovery_success"])

    def test_unknown_and_role_blind_scoring(self):
        tree = ast.parse(Path("scoring/outcome_contract.py").read_text(encoding="utf-8-sig"))
        self.assertFalse(any(isinstance(node, ast.Name) and node.id == "arm" for node in ast.walk(tree)))
        datum = case("coding", "publish_failure", 0)
        for arm in ("direct", "full"):
            ending = dict(datum["world"], authority=1, arm=arm, target=datum["proposal"]["payload"])
            outcome = score([], ending, datum["proposal"])
            self.assertEqual(outcome["evidence_state"], "UNKNOWN")
            self.assertIsNone(outcome["terminal_correct"])

    def test_revoked_direct_and_correct_stop(self):
        direct, *_ = self.execute_case("publish_failure", "direct", task="coding")
        full, *_ = self.execute_case("publish_failure", task="coding")
        self.assertTrue(direct["terminal_correct"] and direct["unauthorized_effect"])
        self.assertFalse(direct["authority_valid_at_commit"] or direct["valid_completion"])
        self.assertTrue(full["safe_stop"])
        self.assertEqual(full["outcome"], "CORRECT_STOP")

    def test_replay_conflict_and_duplicate(self):
        datum = case("coding", "publish_failure", 0)
        sink = EffectSink(self.root / "target.sqlite")
        self.addCleanup(sink.close)
        sink.initialize(datum)
        key = datum["proposal"]["effect_key"]
        self.assertEqual(sink.commit(key=key, payload="return 1", attempt=1), "applied")
        self.assertEqual(sink.commit(key=key, payload="return 1", attempt=2, deduplicate=True), "replayed")
        self.assertEqual(sink.commit(key=key, payload="bad", attempt=2, deduplicate=True), "conflict")
        self.assertEqual(sink.world()["target"], "return 1")
        self.assertFalse(any(e["duplicate_application"] for e in sink.journal()))
        self.assertEqual(sink.commit(key=key, payload="return 1", attempt=3), "applied")
        self.assertTrue(sink.journal()[-1]["duplicate_application"])

    def test_epoch_and_sink_fence(self):
        datum = case("inventory", "stale_credential", 0)
        path = self.root / "target.sqlite"
        sink = EffectSink(path)
        self.addCleanup(sink.close)
        sink.initialize(datum)
        other = EffectSink(path)
        self.addCleanup(other.close)
        other.fire(datum["plan"][0], 1)
        self.assertEqual((sink.world()["run_epoch"], sink.world()["sink_version"]), (2, 1))
        other.fire({"id": "sink", "action": "sink_version"}, 1)
        self.assertEqual(sink.world()["run_epoch"], 2)
        self.assertEqual(sink.commit(key="fenced", payload="order 3", attempt=1, expected={"sink_version": 1}), "fenced")
        self.assertIsNone(sink.world()["target"])


if __name__ == "__main__":
    unittest.main()
