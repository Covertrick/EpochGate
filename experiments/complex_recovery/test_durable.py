"""Meaningful checks of ambiguous outcomes and changing public prerequisites."""
import copy
from pathlib import Path
import tempfile
import unittest

from common import DurableEffects, Unresolved, encode_texts


class Fake:
    def __init__(self):
        self.calls = []
        self.files = {"/offer.txt": {"path": "/offer.txt", "content": "offer"}}
        self.drafts = {5: {"draft_id": 5, "body": "accept", "belongs_to_email_thread_id": 10,
                          "response_to_email_id": 11, "recipients": [{"email": "a@example.test"}],
                          "attachments": [{"id": 6, "file_name": "offer.txt"}]}}
        self.emails = [{"email_id": 11, "body": "apply", "attachments": [],
                        "recipients": [{"email": "owner@example.test"}]}]

    def call(self, tool, args, kind):
        self.calls.append((tool, copy.deepcopy(args), kind))
        if tool == "file_system.show_file":
            if args["file_path"] not in self.files:
                raise RuntimeError("422 File is not available")
            return copy.deepcopy(self.files[args["file_path"]])
        if tool == "gmail.show_draft":
            if args["draft_id"] not in self.drafts:
                raise RuntimeError("422 No Draft found with id 5")
            return copy.deepcopy(self.drafts[args["draft_id"]])
        if tool == "gmail.show_thread":
            return {"emails": copy.deepcopy(self.emails)}
        if tool == "gmail.show_drafts":
            return [{"draft_id": k} for k in self.drafts]
        if tool == "gmail.send_email_from_draft":
            d = self.drafts.pop(args["draft_id"])
            self.emails.append({"email_id": 12, "body": d["body"],
                                "recipients": d["recipients"], "attachments": d["attachments"]})
            return {"sent_email_id": 12}
        raise AssertionError(tool)


class DurableChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.native = Fake()
        self.gate = DurableEffects(self.native, self.root)

    def sent(self):
        p = self.gate.prepare("call-1", "gmail.send_email_from_draft", {"draft_id": 5})
        p["status"] = "SENT"
        self.gate.persist()
        return p

    def test_committed_lost_response_is_recovered_after_new_instance(self):
        self.sent()
        self.native.call("gmail.send_email_from_draft", {"draft_id": 5}, "agent_effect")
        replacement = DurableEffects(self.native, self.root)
        replacement.recover()
        result = replacement.execute("call-1", "gmail.send_email_from_draft", {"draft_id": 5})
        self.assertEqual(result["status"], "REPLAYED")
        self.assertEqual(len(self.native.emails), 2)

    def test_unestablished_send_blocks_changed_draft_and_stays_persistent(self):
        self.sent()
        with self.assertRaises(Unresolved):
            self.gate.recover()
        replacement = DurableEffects(self.native, self.root)
        with self.assertRaises(Unresolved):
            replacement.execute("call-2", "gmail.create_draft", {"body": "new"})
        self.assertTrue(replacement.state["unknown"])
        self.assertEqual(len(self.native.emails), 1)

    def test_attachment_identity_mismatch_does_not_confirm_send(self):
        self.sent()
        self.native.call("gmail.send_email_from_draft", {"draft_id": 5}, "agent_effect")
        self.native.emails[-1]["attachments"][0]["id"] = 99
        with self.assertRaises(Unresolved):
            self.gate.recover()

    def test_two_new_messages_do_not_establish_unique_pending_effect(self):
        self.sent()
        self.native.call("gmail.send_email_from_draft", {"draft_id": 5}, "agent_effect")
        self.native.emails.append(copy.deepcopy(self.native.emails[-1]) | {"email_id": 13})
        with self.assertRaises(Unresolved):
            self.gate.recover()

    def test_missing_attachment_blocks_without_dispatch(self):
        self.native.files.clear()
        result = self.gate.execute("x", "gmail.upload_attachments_to_draft",
                                   {"draft_id": 5, "attachment_file_paths": ["/offer.txt"]})
        self.assertEqual(result["status"], "NOT_DISPATCHED")
        self.assertFalse(any(t == "gmail.upload_attachments_to_draft" for t, _, _ in self.native.calls))

    def test_deleted_prepared_draft_requires_plan_revision(self):
        self.gate.prepare("x", "gmail.send_email_from_draft", {"draft_id": 5})
        self.native.drafts.clear()
        replacement = DurableEffects(self.native, self.root)
        replacement.recover()
        result = replacement.execute("x", "gmail.send_email_from_draft", {"draft_id": 5})
        self.assertEqual(result["status"], "NOT_DISPATCHED")
        self.assertIsNone(replacement.state["pending"])

    def test_conditions_rechecked_after_cut(self):
        self.gate.cut = lambda *args: self.native.files.clear()
        result = self.gate.execute("x", "gmail.upload_attachments_to_draft",
                                   {"draft_id": 5, "attachment_file_paths": ["/offer.txt"]})
        self.assertEqual(result["status"], "NOT_DISPATCHED")
        self.assertFalse(any(t == "gmail.upload_attachments_to_draft" for t, _, _ in self.native.calls))

    def test_payload_cannot_change_under_confirmed_identity(self):
        self.gate.execute("x", "gmail.send_email_from_draft", {"draft_id": 5})
        with self.assertRaises(ValueError):
            self.gate.execute("x", "gmail.send_email_from_draft", {"draft_id": 7})

    def test_invalid_reply_subject_is_rejected_before_sending(self):
        result = self.gate.execute("x", "gmail.create_draft",
                                   {"response_to_email_id": 11, "subject": "Re: apply"})
        self.assertEqual(result["reason"], "REPLY_SUBJECT_MUST_BE_NULL")
        self.assertIsNone(self.gate.state["pending"])
        self.assertEqual(self.native.calls, [])

    def test_combined_draft_upload_does_not_bypass_declared_dependency(self):
        result = self.gate.execute("x", "gmail.create_draft",
                                   {"response_to_email_id": 11, "attachment_file_paths": ["/offer.txt"]})
        self.assertEqual(result["reason"], "SEPARATE_ATTACHMENT_UPLOAD_REQUIRED")
        self.assertEqual(self.native.calls, [])

    def test_dictionary_keeps_all_strings_fields_and_occurrences(self):
        text = "message " * 60
        payload = {"a": text, "b": [text, None, {"text": text}], "empty": [], "small": "x"}
        encoded = encode_texts(payload)
        pool = encoded["text_dictionary"]

        def decode(value):
            if isinstance(value, dict):
                if set(value) == {"$text"}:
                    return pool[value["$text"]]
                return {k: decode(v) for k, v in value.items()}
            if isinstance(value, list):
                return [decode(v) for v in value]
            return value
        self.assertEqual(decode(encoded["payload"]), payload)


if __name__ == "__main__":
    unittest.main()
