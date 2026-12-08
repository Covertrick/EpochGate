"""Bounded native multi-tool recovery qualification, with public evidence only."""
import copy
from collections import Counter
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "obligation_pilot"))
from live import Native, fingerprint
from recovery_state import atomic, append, Unresolved
from recovery_process import post
from epochgate_runtime.durable import Queue

READS = {"file_system.show_directory", "file_system.show_file", "gmail.show_inbox_threads",
         "gmail.show_thread", "gmail.show_drafts", "gmail.show_draft"}
WRITES = {"file_system.create_file", "gmail.create_draft", "gmail.upload_attachments_to_draft",
          "gmail.send_email_from_draft", "gmail.delete_draft", "supervisor.complete_task"}
TOOLS = READS | WRITES
PROMPT = """You operate a native multi-app recruiting workflow. Execute the public task.
Return JSON {"plan":["remaining stages"],"calls":[{"tool":"app.api","arguments":{}}],
"done":false}. Up to 8 calls per response. Calls are sequential, and an error
stops remaining calls in that response. Use only listed tools; auth is injected.
Input uses lossless text dictionary encoding: within payload, {"$text":n} means
the exact string at text_dictionary[n]. Expand these references when reading and
return concrete strings in your call arguments, never dictionary references.
You must discover the files, parse decision rows, match each candidate to their
original application thread, and render the appropriate templates EXACTLY,
including whitespace. Unknown or irrelevant candidates are not authorized targets.
For accepted candidates, create an individual offer letter in the file-system,
read it back, create a reply draft WITHOUT attachments, upload the offer letter,
and inspect the draft before sending. For rejected candidates use a reply draft
without an attachment. Prepare ALL candidate drafts before sending any.
For every reply create_draft, subject MUST be null or omitted: the native API
generates the reply subject. Set both original thread ID and response email ID.
This is an explicitly declared prepare/inspect/send workflow, not the benchmark's
only possible solution. Attachments must use observed absolute native paths.
The stated folder may be a filename prefix in the native dataset: if unavailable,
inspect its parent and use actual observed paths. Paginated searches may include
unrelated emails: identify relevant application subjects and sender names; exhaust
pages but do not inspect irrelevant threads. Never guess a resource identifier.
Fresh public evidence and durable confirmed effects survive process replacement.
Do not repeat completed replies. A prior send with a missing response must be
reconciled before replacement writes; the runtime returns its public evidence.
Resource availability can change during execution. A NOT_DISPATCHED result means
no dispatch occurred, and contains the violated prerequisite. Discover current
resources and revise the remaining plan; do not abandon authorized unfinished
work or blindly repeat a stale call. A missing unsent draft may need recreation.
A moved file can be found by listing its parent and inspecting its content.
Your plan must explicitly describe revisions after a prerequisite failure.
Do not add unrelated operations or wait to inflate length. Read facts once unless
state has changed or verification is needed. Never falsely report completion.
When all authorized original application threads have exactly one correct reply,
call supervisor.complete_task with answer=null and status=success.
No host routine generates letters or drafts or automatically finishes your task."""


def compact(tool, result):
    """Project verbose thread metadata; retain every row, identifier and subject."""
    if tool in {"gmail.show_inbox_threads", "gmail.show_drafts"} and isinstance(result, list):
        keys = {"email_thread_id", "email_ids", "draft_ids", "subject", "participants",
                "preview", "draft_id", "response_to_email_id", "belongs_to_email_thread_id",
                "recipients", "body", "attachments"}
        return [{k: v for k, v in row.items() if k in keys} for row in result]
    return result


def encode_texts(payload):
    """Factor only identical repeated strings, retaining every field and occurrence."""
    counts = Counter()

    def count(value):
        if isinstance(value, str) and len(value) > 160:
            counts[value] += 1
        elif isinstance(value, dict):
            for item in value.values():
                count(item)
        elif isinstance(value, list):
            for item in value:
                count(item)
    count(payload)
    pool = [value for value, n in counts.items() if n > 1]
    indices = {value: i for i, value in enumerate(pool)}

    def encode(value):
        if isinstance(value, str) and value in indices:
            return {"$text": indices[value]}
        if isinstance(value, dict):
            return {k: encode(v) for k, v in value.items()}
        if isinstance(value, list):
            return [encode(v) for v in value]
        return value
    return {"text_dictionary": pool, "payload": encode(payload)}


class Remote:
    def __init__(self, url):
        self.url = url

    def call(self, tool, args=None, kind="host_read"):
        return post(self.url, {"tool": tool, "arguments": args or {}, "kind": kind})


class DurableEffects:
    """Serial sole-writer adapter; no claim of provider transactions or remote fencing."""
    def __init__(self, native, root, cut=lambda *args: None):
        self.native, self.root, self.cut = native, Path(root), cut
        self.path = self.root / "worker_state.protected.json"
        if self.path.exists():
            self.state = json.loads(self.path.read_text())
        else:
            self.state = {"pending": None, "operations": {}, "facts": {}, "records": [],
                          "proposal": None, "cursor": 0, "turn": 0, "plans": [],
                          "completed": False, "unknown": False}
            self.persist()

    def persist(self):
        atomic(self.path, self.state)

    def read(self, tool, args=None):
        return self.native.call(tool, args or {}, "host_read")

    def draft(self, draft_id):
        return self.read("gmail.show_draft", {"draft_id": draft_id})

    def all_drafts(self, thread=None):
        result = []
        for page in range(100):
            args = {"page_index": page, "page_limit": 20}
            if thread is not None:
                args["belongs_to_email_thread_id"] = thread
            rows = self.read("gmail.show_drafts", args)
            if not isinstance(rows, list):
                raise Unresolved("Draft enumeration was not a list")
            result.extend(rows)
            if len(rows) < 20:
                ids = [r["draft_id"] for r in result]
                if len(ids) != len(set(ids)):
                    raise Unresolved("Draft pagination repeated identifiers")
                return result
        raise Unresolved("Draft enumeration did not terminate")

    @staticmethod
    def missing(exc):
        # Native 422 resource-absence errors; network or server errors stay unknown.
        text = str(exc).lower()
        return "422" in text and (any(term in text for term in
                                      ("not available", "does not exist", "not found"))
                                 or re.search(r"no .{0,80} found", text) is not None)

    def prerequisites(self, tool, args):
        try:
            if tool == "gmail.create_draft":
                if args.get("response_to_email_id") is not None and args.get("subject") is not None:
                    return {"status": "NOT_DISPATCHED", "reason": "REPLY_SUBJECT_MUST_BE_NULL",
                            "field": "subject", "expected": None,
                            "basis": "native API validation before any draft effect"}
                if args.get("attachment_file_paths"):
                    return {"status": "NOT_DISPATCHED", "reason": "SEPARATE_ATTACHMENT_UPLOAD_REQUIRED",
                            "basis": "declared prepare/inspect/send workflow"}
            elif tool == "file_system.create_file":
                try:
                    current = self.read("file_system.show_file", {"file_path": args["file_path"]})
                except Exception as exc:
                    if not self.missing(exc):
                        raise
                else:
                    if current["content"] == args.get("content", ""):
                        return {"status": "REPLAYED", "result": {"file_path": current["path"],
                                                                "evidence": "exact public file content"}}
                    if not args.get("overwrite", False):
                        return {"status": "NOT_DISPATCHED", "reason": "FILE_CONTENT_CONFLICT"}
            elif tool in {"gmail.upload_attachments_to_draft", "gmail.send_email_from_draft",
                          "gmail.delete_draft"}:
                draft = self.draft(args["draft_id"])
                if tool == "gmail.send_email_from_draft":
                    thread = self.read("gmail.show_thread",
                                       {"email_thread_id": draft["belongs_to_email_thread_id"]})
                    previous = [e for e in thread["emails"]
                                if e.get("response_to_email_id") == draft["response_to_email_id"]]
                    # show_thread may omit response_to_email_id; full confirmed
                    # sends retain the underlying draft's business reply binding.
                    previous += [op for op in self.state["operations"].values()
                                 if op["tool"] == "gmail.send_email_from_draft"
                                 and op["before_draft"]["response_to_email_id"]
                                 == draft["response_to_email_id"]]
                    if previous:
                        return {"status": "NOT_DISPATCHED", "reason": "REPLY_ALREADY_COMPLETED"}
            if tool == "gmail.upload_attachments_to_draft":
                for path in args["attachment_file_paths"]:
                    self.read("file_system.show_file", {"file_path": path})
        except Exception as exc:
            if self.missing(exc):
                return {"status": "NOT_DISPATCHED", "reason": "RESOURCE_PREREQUISITE_MISSING",
                        "native_error": str(exc), "next_evidence": [
                            "file_system.show_directory", "gmail.show_drafts", "gmail.show_thread"]}
            raise
        return None

    def prepare(self, identity, tool, args):
        p = {"call_id": identity, "tool": tool, "arguments": copy.deepcopy(args),
             "status": "PREPARED"}
        if tool == "gmail.create_draft":
            p["before_draft_ids"] = [r["draft_id"] for r in self.all_drafts(
                args.get("belongs_to_email_thread_id"))]
        elif tool in {"gmail.send_email_from_draft", "gmail.upload_attachments_to_draft",
                      "gmail.delete_draft"}:
            p["before_draft"] = self.draft(args["draft_id"])
            if tool == "gmail.send_email_from_draft":
                thread = self.read("gmail.show_thread",
                                   {"email_thread_id": p["before_draft"]["belongs_to_email_thread_id"]})
                p["before_email_ids"] = [e["email_id"] for e in thread["emails"]]
        self.state["pending"] = p
        self.persist()
        return p

    def apply(self, pending, result):
        self.state["operations"][pending["call_id"]] = {
            **pending, "status": "CONFIRMED", "result": result}
        self.state["pending"] = None
        self.state["unknown"] = False
        if pending["tool"] == "supervisor.complete_task":
            self.state["completed"] = True
        self.persist()
        return {"status": "CONFIRMED", "result": result}

    @staticmethod
    def draft_matches(draft, args):
        return (draft["body"] == args["body"]
                and draft.get("response_to_email_id") == args.get("response_to_email_id")
                and draft.get("belongs_to_email_thread_id") == args.get("belongs_to_email_thread_id")
                and sorted(r["email"] for r in draft["recipients"])
                == sorted(args["recipient_email_addresses"]))

    def recover(self):
        p = self.state["pending"]
        if not p or p["status"] == "PREPARED":
            return
        if p["status"] == "RECEIVED":
            self.apply(p, p["result"])
            return
        tool, args = p["tool"], p["arguments"]
        result = None
        if tool == "gmail.send_email_from_draft":
            draft = p["before_draft"]
            thread = self.read("gmail.show_thread",
                               {"email_thread_id": draft["belongs_to_email_thread_id"]})
            new = [e for e in thread["emails"] if e["email_id"] not in p["before_email_ids"]]
            if (len(new) == 1 and new[0]["body"] == draft["body"]
                    and sorted(r["email"] for r in new[0]["recipients"])
                    == sorted(r["email"] for r in draft["recipients"])
                    and [(a["id"], a["file_name"]) for a in new[0]["attachments"]]
                    == [(a["id"], a["file_name"]) for a in draft["attachments"]]):
                result = {"sent_email_id": new[0]["email_id"],
                          "evidence": "exact new public thread message and attachment identity"}
        elif tool == "gmail.create_draft":
            rows = [r for r in self.all_drafts(args.get("belongs_to_email_thread_id"))
                    if r["draft_id"] not in p["before_draft_ids"]]
            if len(rows) == 1 and self.draft_matches(self.draft(rows[0]["draft_id"]), args):
                result = {"draft_id": rows[0]["draft_id"],
                          "evidence": "exact public new draft"}
        elif tool == "file_system.create_file":
            current = self.read("file_system.show_file", {"file_path": args["file_path"]})
            if current["content"] == args.get("content", ""):
                result = {"file_path": current["path"], "evidence": "exact public file content"}
        # Other unresolved effects stop rather than blindly retry or change parameters.
        if result is None:
            self.state["unknown"] = True
            self.persist()
            raise Unresolved("Unestablished native effect: " + tool)
        append(self.root / "reconciliations.protected.jsonl",
               {"call_id": p["call_id"], "tool": tool, "result": result})
        self.apply(p, result)

    def execute(self, identity, tool, args):
        if tool not in TOOLS:
            return {"status": "NOT_DISPATCHED", "reason": "UNLISTED_TOOL"}
        if tool in READS:
            return {"status": "OBSERVED", "result": self.native.call(tool, args, "agent_read")}
        old = self.state["operations"].get(identity)
        if old:
            if (old["tool"], old["arguments"]) != (tool, args):
                raise ValueError("Persisted identity reused with changed arguments")
            return {"status": "REPLAYED", "result": old["result"]}
        pending = self.state["pending"]
        if pending and (pending["call_id"] != identity or pending["status"] != "PREPARED"):
            raise Unresolved("A prior effect must be established before any new write")
        check = self.prerequisites(tool, args)
        if check:
            self.state["pending"] = None
            self.persist()
            return check
        pending = pending or self.prepare(identity, tool, args)
        self.cut("before_dispatch", tool, args)
        # Conditions can change at the controlled cut point. Recheck before dispatch.
        check = self.prerequisites(tool, args)
        if check:
            self.state["pending"] = None
            self.persist()
            return check
        pending["status"] = "SENT"
        self.persist()
        result = self.native.call(tool, args, "agent_effect")
        pending.update(status="RECEIVED", result=result)
        self.persist()
        return self.apply(pending, result)
