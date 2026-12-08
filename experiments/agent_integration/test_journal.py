"""Adapter checks without model API calls; these are not evaluation scores."""

import json
from pathlib import Path
import tempfile
import unittest

from business import Business
from epochgate_agent import Journal, Queue, stable
from epochgate_agent import JournalModel
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel
from pydantic_ai.models.wrapper import WrapperModel


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.queue = Queue(str(self.root / "queue.sqlite"))
        self.queue.submit({"test": True}, "real-agent")
        self.lease = self.queue.claim("first", 30)

    def tearDown(self):
        self.temp.cleanup()

    def takeover(self):
        with self.queue.transaction() as db:
            db.execute("UPDATE jobs SET deadline=0 WHERE id='real-agent'")
        return self.queue.claim("second", 30)

    def test_completed_result_replay_does_not_call_tool(self):
        first = Journal(self.root, self.queue, self.lease)
        count = []
        def tool(value):
            count.append(value)
            return {"value": value}
        self.assertEqual(first.tool(tool)(4), {"value": 4})
        second = Journal(self.root, self.queue, self.takeover())
        self.assertEqual(second.tool(tool)(4), {"value": 4})
        self.assertEqual(count, [4])

    def test_unknown_effect_safe_target_replay(self):
        business = Business(self.root)
        first = Journal(self.root, self.queue, self.lease)
        first.begin("reserve", {"args": (), "kwargs": {"flight_id": "F13"}})
        self.assertEqual(business.reserve("F13")["status"], "accepted")
        second = Journal(self.root, self.queue, self.takeover())
        result = second.tool(business.reserve)(flight_id="F13")
        self.assertEqual(result["status"], "replayed")
        self.assertEqual(len(business.state()), 1)

    def test_old_owner_cannot_dispatch(self):
        old = Journal(self.root, self.queue, self.lease)
        self.takeover()
        with self.assertRaisesRegex(RuntimeError, "no longer owns"):
            old.begin("write", {})

    def test_divergent_replay_rejected(self):
        first = Journal(self.root, self.queue, self.lease)
        slot, digest, _ = first.begin("tool", {"value": 1})
        first.end(slot, digest, "tool", {"ok": True})
        second = Journal(self.root, self.queue, self.takeover())
        with self.assertRaisesRegex(RuntimeError, "Replay diverged"):
            second.begin("tool", {"value": 2})

    def test_timestamp_normalization_keeps_content(self):
        self.assertEqual(stable({"timestamp": "a", "run_id": "x", "content": "one"}), {"content": "one"})
        self.assertNotEqual(stable({"content": "one"}), stable({"content": "two"}))


class ModelReplayTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_conversation_replays_without_model_request(self):
        class CountModel(WrapperModel):
            def __init__(self):
                super().__init__(TestModel(custom_output_text="done"))
                self.calls = 0
            async def request(self, *args):
                self.calls += 1
                return await self.wrapped.request(*args)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = Queue(str(root / "queue.sqlite"))
            queue.submit({"test": True}, "real-agent")
            first = queue.claim("first", 30)
            model = CountModel()
            agent = Agent(JournalModel(model, Journal(root, queue, first)))
            self.assertEqual((await agent.run("hello")).output, "done")
            with queue.transaction() as db:
                db.execute("UPDATE jobs SET deadline=0")
            second = queue.claim("second", 30)
            agent = Agent(JournalModel(model, Journal(root, queue, second)))
            self.assertEqual((await agent.run("hello")).output, "done")
            self.assertEqual(model.calls, 1)


if __name__ == "__main__":
    unittest.main()
