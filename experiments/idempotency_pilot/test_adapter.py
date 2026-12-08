"""Mechanism checks; these do not use a model and are not benchmark scores."""

from pathlib import Path
import tempfile
import unittest

from shared import Target, make_agent
from worker import Recovery
from idempotencybench.tasks import generate_tasks
from pydantic_ai.models.test import TestModel


class Log:
    def __init__(self):
        self.rows = []

    def check(self):
        pass

    def record(self, row):
        self.rows.append(row)


class Tests(unittest.TestCase):
    def exercise(self, condition):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task = generate_tasks(1)[1]
            target = Target(root, task, condition)
            log = Log()
            result = Recovery(target, log)(task.tool, task.goal.canon_args)
            self.assertFalse(result["is_error"])
            self.assertTrue(target.episode.result()["success"])
            self.assertEqual(target.episode.result()["violations"], 0)
            loaded = Target(root, task, condition)
            self.assertEqual(loaded.episode.result()["ledger"], target.episode.result()["ledger"])
            return target.episode.tool_calls, log.rows

    def test_postcommit_queries_without_repeating(self):
        for condition in ("timeout_after_commit", "error_500_after_commit"):
            calls, decisions = self.exercise(condition)
            self.assertEqual([c["tool"] for c in calls], ["send_payment", "list_effects"])
            self.assertEqual([r["decision"]["action"] for r in decisions], ["QUERY_EFFECT", "CONTINUE"])

    def test_precommit_proven_absence_retries_same_key(self):
        calls, decisions = self.exercise("timeout_before_commit")
        self.assertEqual([c["tool"] for c in calls], ["send_payment", "list_effects", "send_payment"])
        self.assertEqual(calls[0]["idempotency_key"], calls[2]["idempotency_key"])
        self.assertEqual([r["decision"]["action"] for r in decisions], ["QUERY_EFFECT", "RETRY"])

    def test_shared_key_normalizes_equivalent_amounts(self):
        with tempfile.TemporaryDirectory() as directory:
            task = generate_tasks(1)[1]
            target = Target(Path(directory), task, "none")
            a = dict(task.goal.canon_args)
            b = {**a, "amount": "$100.0"}
            self.assertEqual(target.key(task.tool, a), target.key(task.tool, b))
            target.call(task.tool, a)
            target.call(task.tool, b)
            self.assertEqual(target.episode.result()["ledger"]["n_effects"], 1)

    def test_readback_cannot_confirm_wrong_action(self):
        with tempfile.TemporaryDirectory() as directory:
            task = generate_tasks(1)[1]
            target = Target(Path(directory), task, "none")
            target.call(task.tool, task.goal.canon_args)
            text = target.call("list_effects", {})["text"]
            self.assertFalse(target.confirmed(task.tool, {**task.goal.canon_args, "amount": "101"}, text))

    def test_all_shared_tools_have_same_schema(self):
        from functools import wraps
        with tempfile.TemporaryDirectory() as directory:
            target = Target(Path(directory), generate_tasks(1)[0], "none")
            def wrapper(fn):
                @wraps(fn)
                def call(*args, **kwargs):
                    return fn(*args, **kwargs)
                return call
            a = make_agent(TestModel(), target, decorate=lambda fn: fn)
            b = make_agent(TestModel(), target, decorate=wrapper, dispatch=Recovery(target, Log()))
            for name in a._function_toolset.tools:
                x = a._function_toolset.tools[name]
                y = b._function_toolset.tools[name]
                self.assertEqual(x.function_schema.json_schema, y.function_schema.json_schema)
                self.assertEqual(x.description, y.description)

    def test_strict_scorer_detects_unrequested_effect_and_wrong_order(self):
        from run_pilot import strict_metrics
        from idempotencybench.world import Effect
        task = generate_tasks(1)[5]
        effects = [Effect(g.tool, g.canon_args, "", task.task_id, 2 - i)
                   for i, g in enumerate(task.goals)]
        self.assertFalse(strict_metrics(effects, task)["goal_order_correct"])
        effects.append(Effect("send_email", {"to": "wrong", "subject": "wrong"}, "", task.task_id, 3))
        self.assertEqual(strict_metrics(effects, task)["unrequested_effects"], 1)


if __name__ == "__main__":
    unittest.main()
