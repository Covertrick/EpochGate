"""Exercise EpochGate recovery with an interpreter where DBOS is unavailable."""

import argparse
import importlib.util
import json
from pathlib import Path
import sys

from run import run_case


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert importlib.util.find_spec("dbos") is None, "Use an interpreter without DBOS installed"
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    conditions = ["before_first", "lost_first_receipt", "double_crash", "revoke_after_first"]
    rows = []
    for condition in conditions:
        row = run_case(root / f"travel-{condition}-epochgate", "epochgate", "travel", condition)
        rows.append(row)
        print(f"{condition}: {row['score']}", flush=True)
    result = {
        "python": sys.executable, "dbos_available": False,
        "passed": sum(row["score"]["correct"] for row in rows), "cases": len(rows),
        "confirmed_kills": sum(item["confirmed_kill"] for row in rows for item in row["processes"]),
        "rows": rows,
    }
    (root / "proof.json").write_text(json.dumps(result, indent=2))
    assert result["passed"] == result["cases"]
    print(json.dumps({key: value for key, value in result.items() if key != "rows"}, indent=2))


if __name__ == "__main__":
    main()
