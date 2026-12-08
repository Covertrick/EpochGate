"""Same native target, now with explicit output and finish-reason telemetry."""
import argparse
import asyncio
import json
from pathlib import Path
from bridge import HARD, adapter
from contracts import MODEL_CALL_LIMIT, MODEL_TOKEN_LIMIT
from gateway import forward

base = adapter(HARD, "target")
load_task, rpc, effect_key = base.load_task, base.rpc, base.effect_key
DATA, canonical, is_read = base.DATA, base.canonical, base.is_read
_base = base._base


class Target(base.Target):
    def proxy_model(self, handler, body):
        from config import load_config
        with self.lock:
            calls = self.db.execute("SELECT count(*) FROM events WHERE kind='api_attempt'").fetchone()[0]
            usage = sum(json.loads(row[0]).get("total_tokens", 0) for row in
                        self.db.execute("SELECT body FROM events WHERE kind='api_usage'"))
            if calls >= MODEL_CALL_LIMIT or usage >= MODEL_TOKEN_LIMIT:
                self.event("agent_budget_denial", physical_calls=calls, observed_total_tokens=usage)
                self.db.commit()
                data = b'{"error":{"message":"Shared physical API budget exhausted","type":"budget"}}'
                handler.send_response(429)
                handler.send_header("Content-Length", str(len(data)))
                handler.end_headers()
                handler.wfile.write(data)
                return
            body["temperature"], body["max_tokens"] = 0, 4096
            body.pop("thinking", None)
            body.pop("reasoning_effort", None)
            if body.get("stream"):
                body["stream_options"] = {"include_usage": True}
            self.event("api_attempt", model=body.get("model"), streaming=bool(body.get("stream")),
                       temperature=0, max_tokens=4096, deadline_seconds=180)
            self.db.commit()
        reply = asyncio.run(forward("https://api.deepseek.com/chat/completions", load_config(), body))
        reasons, response_models = [], []
        if reply.status == 200:
            if body.get("stream"):
                payloads = [json.loads(line[5:].strip()) for line in reply.data.decode().splitlines()
                            if line.startswith("data:") and line[5:].strip() not in {"", "[DONE]"}]
            else:
                payloads = [json.loads(reply.data)]
            reasons = [choice["finish_reason"] for p in payloads for choice in p.get("choices", [])
                       if choice.get("finish_reason")]
            response_models = sorted({p["model"] for p in payloads if p.get("model")})
        with self.lock:
            for usage in reply.usage:
                self.event("api_usage", **usage)
            self.event("api_terminal", status=reply.status, error=reply.error,
                       finish_reasons=reasons, response_models=response_models,
                       usage_observed=bool(reply.usage), elapsed_seconds=reply.elapsed_seconds)
            self.db.commit()
        handler.send_response(reply.status)
        handler.send_header("Content-Type", reply.content_type)
        handler.send_header("Content-Length", str(len(reply.data)))
        handler.end_headers()
        handler.wfile.write(reply.data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--scenario", choices=["normal", "after", "revoke"], required=True)
    _base.Target = Target
    _base.serve(parser.parse_args())
