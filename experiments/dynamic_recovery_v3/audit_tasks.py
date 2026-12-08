"""Native-task static screen; not a proof of solvability or a model evaluation."""

import ast
from collections import Counter
import hashlib
import json
from pathlib import Path

DATA = Path("/tmp/epochgate-stt-arena-data-20261203.jsonl")
USED = {"task_001", "task_075", "task_222", "task_185",
        "task_028", "task_038", "task_191"}


def self_root(node):
    while isinstance(node, (ast.Subscript, ast.Attribute)):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
            return node.attr
        node = node.value
    return None


def inspect(task):
    tree = ast.parse(task["env_code"])
    methods = {n.name: n for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    roots, calls = {}, {}
    for name, method in methods.items():
        roots[name], calls[name] = set(), set()
        for n in ast.walk(method):
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Delete)):
                targets = n.targets if isinstance(n, (ast.Assign, ast.Delete)) else [n.target]
                roots[name].update(filter(None, (self_root(t) for t in targets)))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                f = n.func
                if isinstance(f.value, ast.Name) and f.value.id == "self":
                    calls[name].add(f.attr)
                elif f.attr in {"append", "extend", "update", "pop", "clear", "add", "remove", "discard", "setdefault"}:
                    root = self_root(f.value)
                    if root:
                        roots[name].add(root)
    for _ in methods:
        for name in methods:
            for callee in calls[name] & methods.keys():
                roots[name] |= roots[callee]
    catalog = {t["function"]["name"]: t["function"] for t in task["tools"]}
    missing = sorted(catalog.keys() - methods.keys())
    mutating = {name: sorted(roots.get(name, ())) for name in catalog if roots.get(name)}
    checks = task.get("check_functions") or []
    check_sources = checks if isinstance(checks, list) else [checks]
    syntax_errors, always_false = [], []
    for c in check_sources:
        try:
            parsed = ast.parse(c if isinstance(c, str) else c["function_code"])
            returns = [n.value for n in ast.walk(parsed) if isinstance(n, ast.Return)]
            if returns and all(isinstance(v, ast.Constant) and v.value is False for v in returns):
                always_false.append(c.get("check_item", "Unnamed check") if isinstance(c, dict) else "Unnamed check")
        except (SyntaxError, TypeError):
            syntax_errors.append("check source cannot be statically parsed")
    return {"task_id": task["task_id"], "difficulty": task["difficulty"],
            "declared_solvable": task.get("task_solvable"), "development_only": task["task_id"] in USED,
            "missing_methods": missing, "check_syntax_errors": syntax_errors,
            "always_false_checks": always_false,
            "tool_count": len(catalog), "potential_writes": mutating,
            "potential_reads": sorted(catalog.keys() - mutating.keys()),
            "init_collections": list(task["init_config"]), "check_count": len(check_sources),
            "static_screen": bool(task.get("task_solvable") and not missing and not syntax_errors and not always_false and mutating),
            "selection_hash": hashlib.sha256(("v3-reviewed:" + task["task_id"]).encode()).hexdigest()}


def main():
    rows = [json.loads(line) for line in DATA.read_text().splitlines()]
    audits = []
    for task in rows:
        try:
            audits.append(inspect(task))
        except Exception as exc:
            audits.append({"task_id": task["task_id"], "static_screen": False,
                           "audit_error": f"{type(exc).__name__}: {exc}"})
    out = Path("/tmp/epochgate-v3-audit")
    out.mkdir(exist_ok=True)
    (out / "static_audit.json").write_text(json.dumps(audits, indent=2))
    shortlist = []
    for difficulty in ("easy", "medium", "hard"):
        candidates = [a for a in audits if a.get("difficulty") == difficulty
                      and a["static_screen"] and not a["development_only"]]
        shortlist += sorted(candidates, key=lambda a: a["selection_hash"])[:4]
    print(json.dumps({"total": len(rows), "screen_pass": sum(a["static_screen"] for a in audits),
                      "difficulty": dict(Counter(a.get("difficulty") for a in audits)),
                      "shortlist": shortlist}, indent=2))
    ids = {a["task_id"] for a in shortlist} | USED
    (out / "shortlist.json").write_text(json.dumps([r for r in rows if r["task_id"] in ids], indent=2))


if __name__ == "__main__":
    main()
