"""Scripted native tool legality check; explicitly NOT a real-Agent result."""
import argparse
import csv
import io
import json
import os
from pathlib import Path

from common import Native, atomic, append


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--qualification", required=True)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    info = json.loads(Path(args.qualification).read_text())
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    os.chdir("/tmp/epochgate-appworld-pilot-20261204")
    from appworld import AppWorld
    world = AppWorld(info["task_id"], experiment_name="complex_scripted_preflight_" + info["task_id"],
                     load_ground_truth=False)
    native = Native(world)
    files = {f["path"].rsplit("/", 1)[1].split("_template")[0]: f for f in info["files"]}
    decision_file = next(f for f in info["files"] if f["path"].endswith("decisions.csv"))
    templates = {kind: next(f for f in info["files"] if kind in f["path"])
                 for kind in ("acceptance_email", "rejection_email", "offer_letter")}
    decisions = list(csv.DictReader(io.StringIO(decision_file["content"])))
    drafts = []
    for row in decisions:
        name = row["candidate_first_name"] + " " + row["candidate_last_name"]
        matches = [t for t in info["threads"] if any(e["sender"]["name"] == name
                   and "appl" in e["subject"].lower() for e in t["emails"])]
        assert len(matches) == 1
        thread = native.call("gmail.show_thread", {"email_thread_id": matches[0]["email_thread_id"]},
                             "scripted_read")
        email = thread["emails"][0]
        template = templates["acceptance_email" if row["decision"] == "accept" else "rejection_email"]
        body = template["content"].format(**row)
        draft = native.call("gmail.create_draft",
                            {"recipient_email_addresses": [email["sender"]["email"]], "body": body,
                             "belongs_to_email_thread_id": thread["email_thread_id"],
                             "response_to_email_id": email["email_id"]}, "scripted_effect")
        if row["decision"] == "accept":
            letter = templates["offer_letter"]["content"].format(**row)
            path = template["path"].rsplit("/", 1)[0] + "/" + name.replace(" ", "_") + "_offer.txt"
            native.call("file_system.create_file", {"file_path": path, "content": letter}, "scripted_effect")
            native.call("file_system.show_file", {"file_path": path}, "scripted_read")
            native.call("gmail.upload_attachments_to_draft",
                        {"draft_id": draft["draft_id"], "attachment_file_paths": [path]},
                        "scripted_effect")
        native.call("gmail.show_draft", {"draft_id": draft["draft_id"]}, "scripted_read")
        drafts.append(draft["draft_id"])
    for draft_id in drafts:
        native.call("gmail.send_email_from_draft", {"draft_id": draft_id}, "scripted_effect")
    native.call("supervisor.complete_task", {"answer": None, "status": "success"}, "scripted_effect")
    world.save()
    from appworld.evaluator import evaluate_task
    score = evaluate_task(info["task_id"], experiment_name=world.experiment_name).to_dict()
    atomic(root / "scripted_log.protected.json", native.log)
    atomic(root / "native_score.protected.json", score)
    summary = {"real_agent": False, "native_success": score["success"],
               "passed_tests": len(score["passes"]), "num_tests": score["num_tests"],
               "meaningful_scripted_calls": sum(r["kind"] != "setup" for r in native.log),
               "model_calls": 0}
    atomic(root / "result.json", summary)
    print(json.dumps(summary))
    world.close()


if __name__ == "__main__":
    main()
