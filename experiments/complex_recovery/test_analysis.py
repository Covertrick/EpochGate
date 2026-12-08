"""Guard measured dependency and repair claims against false positives."""
import json
from pathlib import Path
import tempfile
import unittest

from analyze import dependency_evidence, repairs


def record(i, tool, args, result, status="CONFIRMED"):
    return {"call_id": f"turn-{i}:call-0", "tool": tool, "arguments": args,
            "answer": {"status": status, "result": result}}


class EvidenceChecks(unittest.TestCase):
    def test_observed_tilde_and_absolute_paths_link_the_same_file_chain(self):
        template = "Dear {candidate_first_name}\n"
        rows = [
            record(0, "file_system.show_file", {"file_path": "~/template.txt"},
                   {"path": "/home/u/template.txt", "content": template}, "OBSERVED"),
            record(1, "file_system.create_file", {"file_path": "~/offer.txt", "content": "Dear Jane\n"},
                   {"file_path": "/home/u/offer.txt"}),
            record(2, "file_system.show_file", {"file_path": "~/offer.txt"},
                   {"path": "/home/u/offer.txt", "content": "Dear Jane\n"}, "OBSERVED"),
            record(3, "gmail.create_draft", {"body": "accept"}, {"draft_id": 5}),
            record(4, "gmail.upload_attachments_to_draft",
                   {"draft_id": 5, "attachment_file_paths": ["/home/u/offer.txt"]}, {}),
            record(5, "gmail.show_draft", {"draft_id": 5}, {}, "OBSERVED"),
            record(6, "gmail.send_email_from_draft", {"draft_id": 5}, {}),
        ]
        self.assertEqual(dependency_evidence(rows)["max_observed_depth"], 6)

    def test_unrelated_send_does_not_count_as_deleted_draft_repair(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "changes.protected.jsonl").write_text(json.dumps(
                {"kind": "delete_unsent_draft", "arguments": {"draft_id": 5}}) + "\n")
            rows = [
                record(0, "gmail.create_draft", {"response_to_email_id": 7}, {"draft_id": 5}),
                record(1, "gmail.send_email_from_draft", {"draft_id": 5}, {}, "NOT_DISPATCHED"),
                record(2, "gmail.send_email_from_draft", {"draft_id": 6}, {}),
            ]
            evidence = repairs(root, rows)
            self.assertTrue(evidence[0]["prerequisite_failure_observed"])
            self.assertFalse(evidence[0]["successful_different_call_observed"])


if __name__ == "__main__":
    unittest.main()
