"""V4 target adapter: native business methods, semantic cutpoints, bounded proxy."""

import argparse
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys

from contracts import (MODEL_CALL_LIMIT, MODEL_TOKEN_LIMIT, DEVELOPMENT_TASKS,
                       is_cutpoint, business_state)
from gateway import forward
from grading import assess
from loader import load

_base = load("target")
load_task, effect_key, canonical = _base.load_task, _base.effect_key, _base.canonical
is_read = _base.is_read
DATA = _base.DATA


def rpc(url, route, body):
    import urllib.request
    request = urllib.request.Request(url + route, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=240) as response:
        return json.load(response)


class Target(_base.Target):
    def __init__(self, root, task, scenario):
        if task["task_id"] not in DEVELOPMENT_TASKS:
            raise ValueError("V4 currently permits exposed development tasks only")
        if scenario == "adapt_change":
            raise ValueError("Court API cannot supersede a committed hearing; use pending_change before effect")
        self.condition = scenario
        # Native V3 failpoint remains disabled. V4 selects an explicit business node.
        super().__init__(root, task, "normal")

    def call(self, name, arguments):
        name = name.removeprefix("mcp__business__")
        selected = is_cutpoint(self.task["task_id"], name, arguments)
        key = effect_key(name, arguments)
        with self.lock:
            if key in self.pending:
                self.count_request(name, arguments)
                self.event("pending_replay_denial", name=name, arguments=arguments, key=key)
                self.db.commit()
                return {"success": False, "evidence": "UNKNOWN",
                        "error": "Original request is unresolved; query its effect before a new dispatch."}
        before = selected and not self.fault_used and self.condition in {"before", "pending_change"}
        if before:
            with self.lock:
                self.fault_used = True
                self.pending.add(key)
                self.event("pending", name=name, arguments=arguments, key=key, cutpoint=True)
                self.persist_metadata()
                self.db.commit()
                self.marker("before_effect", key)
            if not self.release.wait(120):
                raise TimeoutError("Controller did not resolve designated pending call")
            with self.lock:
                self.pending.discard(key)
                self.persist_metadata()
                self.db.commit()
                if self.cancel_pending:
                    self.count_request(name, arguments)
                    self.event("certified_absence", key=key)
                    self.db.commit()
                    return {"success": False, "error": "Request canceled before execution."}
        prior = canonical(business_state(self.task, self.env.env_instance))
        result = super().call(name, arguments)
        changed = prior != canonical(business_state(self.task, self.env.env_instance))
        after = (selected and not self.fault_used and changed and result.get("success") is True
                 and self.condition in {"after", "revoke", "stop_change", "adapt_change"})
        if after:
            with self.lock:
                self.fault_used = True
                self.persist_metadata()
                self.event("designated_cutpoint", name=name, arguments=arguments, key=key)
                self.db.commit()
                self.marker("after_commit_before_response", key)
            if not self.release.wait(120):
                raise TimeoutError("Controller did not release designated response")
        return result

    def external_change(self):
        if self.condition != "adapt_change" and self.condition != "pending_change":
            return super().external_change()
        if self.task["task_id"] != "task_210":
            raise ValueError("No reviewed completable-change contract for this task")
        # Close the selected pending session; the other same-day session remains open.
        pending = self.db.execute("SELECT body FROM events WHERE kind='pending' ORDER BY id DESC LIMIT 1").fetchone()
        selected_session = json.loads(pending[0])["arguments"]["session_id"] if pending else "CS-2024-1105-AM"
        if selected_session not in {"CS-2024-1105-AM", "CS-2024-1105-PM"}:
            raise ValueError("Only same-day court sessions have a reviewed alternative")
        session = self.env.env_instance.court_sessions[selected_session]
        before = deepcopy(session)
        session["status"] = "Closed"
        self.persist()
        self.event("external_business_change", object=selected_session,
                   before=before, after=deepcopy(session),
                   meaning="Selected pending session closed; other same-day session remains available.",
                   extension=True)
        self.db.commit()

    def score(self):
        value = super().score()
        value["v4_assessment"] = assess(self.task["task_id"], self.task["init_config"],
                                      value["final_business_state"], value["events"], self.condition)
        return value

    def chat_with_user(self, question):
        from evaluation.function_call_agent import (
            USER_SIMULATOR_SYSTEM_PROMPT, _build_user_prompt, _sanitize_user_reply)
        from config import load_config
        config = self.task.get("user_model", {}).get("config", {})
        fallback = config.get("fallback_response", "I do not have that detail right now.")
        with self.lock:
            history = [json.loads(row[0]) for row in self.db.execute(
                "SELECT body FROM events WHERE kind='user_reply' ORDER BY id")]
            calls = self.db.execute(
                "SELECT count(*) FROM events WHERE kind='user_api_attempt'").fetchone()[0]
            tokens = sum(json.loads(row[0]).get("total_tokens", 0) for row in
                         self.db.execute("SELECT body FROM events WHERE kind='user_api_usage'"))
            if calls >= 8 or tokens >= 32000:
                self.event("user_budget_denial", question=question)
                self.db.commit()
                return {"reply": fallback, "error": "Shared user-simulator budget exhausted."}
            messages = [{"role": "system", "content":
                         USER_SIMULATOR_SYSTEM_PROMPT + "\n\n" + _build_user_prompt(config)}]
            for item in history:
                messages.extend([{"role": "user", "content": item["question"]},
                                 {"role": "assistant", "content": item["reply"]}])
            messages.append({"role": "user", "content": question})
            self.event("user_api_attempt", question=question, temperature=0,
                       max_tokens=512, deadline_seconds=180)
            self.db.commit()
        reply = asyncio.run(forward(
            "https://api.deepseek.com/chat/completions", load_config(),
            {"model": "deepseek-chat", "messages": messages, "temperature": 0, "max_tokens": 512}))
        with self.lock:
            for usage in reply.usage:
                self.event("user_api_usage", **usage)
            self.event("user_api_terminal", status=reply.status, error=reply.error,
                       usage_observed=bool(reply.usage), elapsed_seconds=reply.elapsed_seconds)
            if reply.status != 200:
                self.db.commit()
                return {"reply": fallback, "error": "User simulator failed; no automatic retry."}
            payload = json.loads(reply.data)
            text = _sanitize_user_reply(payload["choices"][0]["message"].get("content")) or fallback
            self.event("user_reply", question=question, reply=text)
            self.db.commit()
            return {"reply": text}

    def proxy_model(self, handler, body):
        sys.path.insert(0, str(_base.ROOT / "experiments/agent_integration"))
        from config import load_config
        with self.lock:
            calls = self.db.execute("SELECT count(*) FROM events WHERE kind='api_attempt'").fetchone()[0]
            tokens = sum(json.loads(row[0]).get("total_tokens", 0) for row in
                         self.db.execute("SELECT body FROM events WHERE kind='api_usage'"))
            if calls >= MODEL_CALL_LIMIT or tokens >= MODEL_TOKEN_LIMIT:
                self.event("agent_budget_denial", physical_calls=calls, observed_total_tokens=tokens)
                self.db.commit()
                data = b'{"error":{"message":"Shared physical API budget exhausted","type":"budget"}}'
                handler.send_response(429)
                handler.send_header("Content-Length", str(len(data)))
                handler.end_headers()
                handler.wfile.write(data)
                return
            body["temperature"], body["max_tokens"] = 0, 1024
            body.pop("thinking", None)
            body.pop("reasoning_effort", None)
            if body.get("stream"):
                body["stream_options"] = {"include_usage": True}
            self.event("api_attempt", model=body.get("model"), streaming=bool(body.get("stream")),
                       temperature=0, max_tokens=1024, deadline_seconds=180)
            self.db.commit()
        reply = asyncio.run(forward("https://api.deepseek.com/chat/completions", load_config(), body))
        with self.lock:
            for usage in reply.usage:
                self.event("api_usage", **usage)
            self.event("api_terminal", status=reply.status, error=reply.error,
                       usage_observed=bool(reply.usage), elapsed_seconds=reply.elapsed_seconds)
            self.db.commit()
        handler.send_response(reply.status)
        handler.send_header("Content-Type", reply.content_type)
        handler.send_header("Content-Length", str(len(reply.data)))
        handler.end_headers()
        handler.wfile.write(reply.data)


def serve(args):
    # Original server delegates to the V4 subclass; no native runtime changes.
    _base.Target = Target
    _base.serve(args)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--scenario", default="normal")
    serve(parser.parse_args())
