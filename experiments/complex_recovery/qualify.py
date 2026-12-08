"""Measure a public task using native read APIs before any paid Agent run."""
import argparse
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "obligation_pilot"))
from live import Native
from recovery_state import atomic


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--folder", required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--since", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    os.chdir("/tmp/epochgate-appworld-pilot-20261204")
    from appworld import AppWorld
    world = AppWorld(args.task, experiment_name="complex_public_qualification_" + args.task,
                     load_ground_truth=False)
    native = Native(world)
    try:
        paths = native.call("file_system.show_directory", {"directory_path": args.folder})
    except Exception as exc:
        paths = native.call("file_system.show_directory", {"directory_path": "~/"})
        prefix = args.folder.removeprefix("~/")
        paths = [path for path in paths if prefix in path and not path.endswith("/")]
        if not paths:
            atomic(root / "qualification.protected.json",
                   {"task_id": args.task, "error": str(exc), "public_api_log": native.log})
            world.close()
            return
    files = [native.call("file_system.show_file", {"file_path": path}) for path in paths
             if "." in path.rsplit("/", 1)[-1]]
    threads = []
    for page in range(30):
        rows = native.call("gmail.show_inbox_threads",
                          {"query": args.query, "min_created_at": args.since,
                           "page_limit": 20, "page_index": page})
        if not isinstance(rows, list):
            raise ValueError("Expected paginated thread list")
        threads.extend(rows)
        if len(rows) < 20:
            break
    details = [native.call("gmail.show_thread", {"email_thread_id": r["email_thread_id"]})
               for r in threads]
    atomic(root / "qualification.protected.json",
           {"task_id": args.task, "instruction": world.task.instruction,
            "files": files, "threads": details, "public_api_log": native.log})
    print(json.dumps({"task": args.task, "paths": paths, "thread_count": len(threads),
                      "sample_thread": details[:1], "files": files}, ensure_ascii=False))
    world.close()


if __name__ == "__main__":
    main()
