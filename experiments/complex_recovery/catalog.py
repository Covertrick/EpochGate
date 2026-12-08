"""Select candidates from public instructions only, never hidden solutions."""
import json
from pathlib import Path
import re

DATA = Path("/tmp/epochgate-appworld-pilot-20261204/data")
APPS = ("amazon", "gmail", "venmo", "splitwise", "spotify", "todoist",
        "simple note", "file system", "filesystem", "email", "notes")


def candidates():
    rows = []
    for split in ("train", "dev", "test_challenge"):
        for task_id in (DATA / "datasets" / f"{split}.txt").read_text().split():
            spec = json.loads((DATA / "tasks" / task_id / "specs.json").read_text())
            text = spec["instruction"]
            rows.append({"task_id": task_id, "split": split, "instruction": text,
                         "named_apps": [app for app in APPS if app in text.lower()],
                         "dependency_words": len(re.findall(
                             r"\b(after|before|each|only|except|already|remaining|then|if|until)\b",
                             text.lower()))})
    return rows


if __name__ == "__main__":
    rows = candidates()
    for row in sorted(rows, key=lambda r: len(r["instruction"]), reverse=True)[:90]:
        print(json.dumps(row, ensure_ascii=False))
