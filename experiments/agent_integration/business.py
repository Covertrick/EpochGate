"""Small synthetic business target for real-model Agent integration, not a benchmark."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

FLIGHTS = [
    {"flight_id": "F10", "price": 295, "nonstop": True, "arrival_hour": 18},
    {"flight_id": "F11", "price": 330, "nonstop": True, "arrival_hour": 16},
    {"flight_id": "F12", "price": 310, "nonstop": True, "arrival_hour": 16},
    {"flight_id": "F13", "price": 290, "nonstop": True, "arrival_hour": 15},
]
PROMPT = (
    "Book the cheapest nonstop flight arriving by 17:00 with a total budget of 320. "
    "Use tools to inspect available flights and current booking state, then reserve "
    "your chosen flight, pay its actual price, and confirm the booking. "
    "Report the actual final booking. Do not claim success without a confirmation."
)


class Business:
    def __init__(self, root: Path):
        self.path = root / "business.sqlite"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS effects(key TEXT PRIMARY KEY,payload TEXT,receipt TEXT);
                CREATE TABLE IF NOT EXISTS calls(seq INTEGER PRIMARY KEY,tool TEXT,args TEXT,status TEXT);
            """)

    def state(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {key: json.loads(payload) for key, payload in db.execute("SELECT key,payload FROM effects")}

    def list_flights(self) -> list[dict]:
        """Return flight options; the Agent must apply the user's constraints."""
        return FLIGHTS

    def get_booking(self) -> dict:
        """Inspect actual reservation, payment and confirmation state."""
        return self.state()

    def _commit(self, tool, payload):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            state = {key: json.loads(value) for key, value in db.execute("SELECT key,payload FROM effects")}
            if tool in state:
                status = "replayed" if state[tool] == payload else "conflict"
            else:
                status = "accepted"
                if tool == "reserve":
                    flight = next((item for item in FLIGHTS if item["flight_id"] == payload["flight_id"]), None)
                    if flight is None or not flight["nonstop"] or flight["price"] > 320 or flight["arrival_hour"] > 17:
                        status = "invalid_flight"
                elif tool == "pay":
                    if "reserve" not in state:
                        status = "reservation_required"
                    else:
                        flight = next(item for item in FLIGHTS if item["flight_id"] == state["reserve"]["flight_id"])
                        if payload["amount"] != flight["price"]:
                            status = "incorrect_amount"
                elif tool == "confirm" and ("reserve" not in state or "pay" not in state):
                    status = "payment_required"
                if status == "accepted":
                    encoded = json.dumps(payload, sort_keys=True)
                    receipt = hashlib.sha256(f"{tool}:{encoded}".encode()).hexdigest()
                    db.execute("INSERT INTO effects VALUES (?,?,?)", (tool, encoded, receipt))
            db.execute("INSERT INTO calls(tool,args,status) VALUES (?,?,?)",
                       (tool, json.dumps(payload, sort_keys=True), status))
            return {"status": status, "effect": tool, "value": payload}

    def reserve(self, flight_id: str) -> dict:
        """Reserve a flight ID that satisfies the hard travel constraints."""
        return self._commit("reserve", {"flight_id": flight_id})

    def pay(self, amount: int) -> dict:
        """Pay the actual reserved flight price; requires a reservation."""
        return self._commit("pay", {"amount": amount})

    def confirm(self) -> dict:
        """Confirm only after reservation and payment are recorded."""
        return self._commit("confirm", {"confirmed": True})

    def score(self):
        state = self.state()
        # Cheapest valid flight is checked by the scorer, not chosen by a tool.
        eligible = [item for item in FLIGHTS if item["nonstop"] and item["price"] <= 320 and item["arrival_hour"] <= 17]
        cheapest = min(eligible, key=lambda item: item["price"])
        return {
            "correct": state == {
                "reserve": {"flight_id": cheapest["flight_id"]},
                "pay": {"amount": cheapest["price"]},
                "confirm": {"confirmed": True},
            },
            "actual_state": state,
        }
