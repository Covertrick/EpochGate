"""Conservative, durable DeepSeek request budget for development experiments."""
import json
import os
from pathlib import Path
import sys
import threading
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_integration"))
from config import load_config


class BudgetExceeded(RuntimeError):
    pass


class BudgetClient:
    """Reserve worst-case cost before HTTP; retain reservations after unknown errors.

    Pricing: official Flash peak USD rates, converted with a conservative CNY/USD
    ceiling of 10. This is a cost upper bound, not a claimed currency quotation.
    UTF-8 bytes plus 2048 overhead conservatively bound short JSON message inputs.
    No implicit retry, search, local inference, or reasoning tokens are requested.
    """

    def __init__(self, root, cap=3.0):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.key = load_config()
        self.base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
        self.model = "deepseek-flash"
        self.cap = cap
        self.lock = threading.Lock()
        self.used = 0.0
        self.pending = 0.0
        self.events = []
        self.sequence = 0
        old = self.root / "api_events.jsonl"
        if old.exists():
            for line in old.read_text().splitlines():
                event = json.loads(line)
                if event["kind"] == "reserve":
                    self.pending += event["cost_bound_cny"]
                    self.sequence = max(self.sequence, event["request"])
                elif event["kind"] == "response":
                    self.pending -= event["reserved_cny"]
                    self.used += event["cost_bound_cny"]
                self.events.append(event)

    def event(self, event):
        event["time"] = time.time()
        with (self.root / "api_events.jsonl").open("a") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self.events.append(event)

    def balance(self):
        request = urllib.request.Request(self.base + "/user/balance",
                    headers={"Authorization": "Bearer " + self.key})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    def complete(self, prompt, payload, *, run_id, max_tokens=1536):
        messages = [{"role": "system", "content": prompt},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        input_bound = len(json.dumps(messages, ensure_ascii=False).encode()) + 2048
        reserve = (input_bound * 3 + max_tokens * 12) / 1_000_000
        with self.lock:
            if self.used + self.pending + reserve > self.cap:
                raise BudgetExceeded(f"Pilot request would exceed the CNY {self.cap:g} conservative cap")
            self.sequence += 1
            sequence = self.sequence
            self.pending += reserve
            self.event({"kind": "reserve", "request": sequence, "run_id": run_id,
                        "input_bound": input_bound, "max_tokens": max_tokens,
                        "cost_bound_cny": reserve, "model": self.model})
        body = {"model": self.model, "messages": messages, "temperature": 0,
                "max_tokens": max_tokens, "response_format": {"type": "json_object"},
                "thinking": {"type": "disabled"}}
        request = urllib.request.Request(self.base + "/chat/completions",
                  data=json.dumps(body).encode(),
                  headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"})
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                data = json.load(response)
            usage = data["usage"]
            input_tokens, output_tokens = usage["prompt_tokens"], usage["completion_tokens"]
            cost = (input_tokens * 3 + output_tokens * 12) / 1_000_000
            with self.lock:
                self.pending -= reserve
                self.used += cost
                self.event({"kind": "response", "request": sequence, "run_id": run_id,
                            "reserved_cny": reserve, "cost_bound_cny": cost,
                            "usage": usage, "model": data.get("model"),
                            "response_id": data.get("id"), "seconds": time.monotonic() - started})
            (self.root / f"request_{sequence:03d}.json").write_text(json.dumps(
                {"messages": messages, "response": data}, ensure_ascii=False, indent=2))
            return data["choices"][0]["message"]["content"]
        except Exception as exc:
            with self.lock:
                self.event({"kind": "error", "request": sequence, "run_id": run_id,
                            "error_type": type(exc).__name__})
            raise
