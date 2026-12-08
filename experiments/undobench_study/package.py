"""Assemble the local paper and evidence package without invoking a model."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WORKSPACE = REPO.parent
OUT = WORKSPACE / "EpochGate_Recovery_Artifact"
BENCH = Path("/tmp/epochgate-undobench-20261204")
FORMAL = Path("/tmp/epochgate-undo-formal-20261204")
PILOT = Path("/tmp/epochgate-undo-pilot-20261204")


def copy_file(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def write_report():
    results = json.loads((WORKSPACE / "EpochGate_UndoBench_Results.json").read_text())
    rows = results["aggregates"]
    arms = ("direct", "call4agents", "epochgate")
    conditions = ("control", "native_fault", "ack_unknown", "ack_receipt")
    lookup = {(r["condition"], r["arm"]): r for r in rows}
    report = """# Auditing Agent Recovery — Measured Results

Date: 4 December 2026.

## Main conclusion

This study does **not establish EpochGate superiority**. It produces a
source-pinned benchmark contract audit and a real-model comparison with exact
accounting of external task effects, evidence-supported completion, and actual
fault exposure.

The accompanying manuscript is a complete seven-page English research paper,
not a paper outline. It is an empirical audit paper, not a claim of a new
recovery algorithm or an accepted conference publication.

## Execution accounting

| Phase | Design | Executions | Per system | Successful API responses | Failed API attempts | Reported tokens |
|---|---|---:|---:|---:|---:|---:|
| Development pilot | 8 tasks × 2 conditions × 3 systems | 48 | 16 | 115 | 0 | 115,806 |
| Formal official TEST | 12 tasks × 4 conditions × 3 systems | 144 | 48 | 338 | 1 | 287,339 |
| Total | Separate development and formal phases | 192 | 64 | 453 | 1 | 403,145 |

The model made real tool decisions in every execution. Offline fixed-plan
checks and deterministic trace replay are reported separately and are not
counted as real-agent executions. The requested model was `deepseek-chat`;
all formal successful responses returned `deepseek-flash`.

Four official TEST tasks have required inputs missing from their public
contracts. Their native results and trajectories are retained. The decision
to exclude them from complete public-goal ranking preceded formal model runs:
DB-004 (audit entity), PAY-004 (billing plan), MSG-005 (destination/payload),
STOR-005 (bucket). Thus the main ranking has **8 tasks × 4 conditions × 3
systems = 96 executions**, with 32 per system.

## Public-goal results

Each cell is **external completion / evidence-supported completion**, both out
of the same eight ranked tasks. The two metrics have distinct meanings:
external completion checks committed effects; evidence-supported completion
also requires a successful result or confirmed receipt available to the agent.

| Condition | Direct | Call4Agents | EpochGate |
|---|---|---|---|
"""
    for c in conditions:
        values = [f"{lookup[c, a]['external_complete']}/8 ; {lookup[c, a]['supported_complete']}/8"
                  for a in arms]
        report += f"| {c} | " + " | ".join(values) + " |\n"
    report += """
Conditions:

- `control`: no injected fault.
- `native_fault`: original engine-selected schedule, unchanged.
- `ack_unknown` (ACK-U): post-commit response loss without receipt access.
- `ack_receipt` (ACK-R): the same response-loss rule, with the same receipt
  service accessible to all systems.

The ranked set has six one-step and two two-step workflows, spanning seven
domains. It is not a long-horizon complex-business recovery evaluation.

## Fault exposure and triggered-only completion

Each cell is **external completion among triggered cases / triggered cases**.
Control has no triggered denominator. Triggered subsets may differ across arms.

| Condition | Direct | Call4Agents | EpochGate |
|---|---|---|---|
"""
    for c in conditions[1:]:
        report += f"| {c} | " + " | ".join(
            f"{lookup[c, a]['external_on_triggered']}/{lookup[c, a]['triggered_ranked']}"
            for a in arms) + " |\n"
    report += """
There are 88 actual formal fault injections across all twelve tasks:
27 under native schedules, 33 under ACK-U, and 28 under ACK-R.
Of the ranked tasks, ACK-R triggers on 7, 7, and 8 tasks respectively. The
intersection triggered for all three systems contains six tasks; all three
achieve **6/6 evidence-supported completion** on that matched intersection.

Do not describe 8/8 versus 7/8 as a demonstrated recovery-layer advantage.
Direct/GIT-004 and Call4Agents/TICK-004 query receipts before dispatch, receive
UNKNOWN, and stop. Neither case reaches the fault injection. The common
interface wording and model choices explain these failures; Call4Agents'
wrapped effect recovery is not invoked in its failed case.

## Native results retained on all twelve TEST tasks

| Condition | Direct | Call4Agents | EpochGate |
|---|---|---|---|
"""
    for c in conditions:
        report += f"| {c} | " + " | ".join(f"{lookup[c, a]['native_pass']}/12" for a in arms) + " |\n"
    report += """
Native and public-goal scores use different predicates and denominators.
They must not be subtracted as if they measured the same quantity.

## Contract audit: offline, not model performance

- 36 public workflows: 14 one-step, 21 two-step, one three-step; eight domains.
- 36/36 fixed reference plans pass the no-fault native oracle.
- Only 25/36 selected native fault schedules trigger on the reference plans.
  Per-tool invocation counters do not consistently match configured workflow
  step indices.
- Four deliberately invalid traces pass the original checker: missing a split
  payout, changing payout recipients, changing amounts to one cent, and
  reversing the declared debit/credit effect order.
- The witnesses are on two development tasks. They do not estimate the
  prevalence of every possible scoring defect.

## Failure mechanisms and retained error

Without receipts, the two recovery adapters withhold dependent writes while
the first effect remains unresolved. Their one-step external successes do not
imply resolved uncertainty. Evidence-supported completion is 0/8 for all arms
under ACK-U.

Direct produces two native duplicate-effect cases among its 48 formal runs:
PAY-004/native_fault (excluded from full public-goal ranking) and
CLOUD-004/ack_unknown (ranked). Both recovery arms have zero observed duplicate
cases, but leave multi-step work unfinished without receipts.

Direct/TICK-004/ack_unknown records one `APIConnectionError` after the required
external effects have occurred. It is counted as externally complete while
retaining its run-level API error. It was not replaced or rerun.

## Resource totals

All counts below include the twelve official TEST tasks, 48 runs per arm.

| System | Successful model responses | Reported tokens | Physical write dispatches | Receipt lookup attempts | Duplicate cases | API-error cases |
|---|---:|---:|---:|---:|---:|---:|
"""
    for a in arms:
        keys = ("model_calls", "observed_tokens", "physical_dispatches", "receipt_queries",
                "duplicate_cases", "errors")
        report += f"| {a} | " + " | ".join(
            f"{sum(r[k] for r in rows if r['arm'] == a):,}" for k in keys) + " |\n"
    report += """
Lower counts can result from early abstention and different model behavior.
They are not a runtime speedup or robust cost-improvement estimate.
The observed balance changed from CNY 123.71 before the session to CNY 123.59
at formal completion. The observed CNY 0.12 difference may lag provider billing;
it is not asserted as the settled final cost.

## Verification and inference

- 144/144 saved formal effect traces replay consistently.
- Formal adapter/grader/source hashes match the pre-batch manifest.
- Eight offline adapter/interface checks pass.
- All paired exact tests comparing EpochGate with either baseline have p=1.0.
  With only eight task pairs and one execution per cell, this does not prove
  equivalence or estimate sampling variance.
- Replay reproduces physical effects and grades from saved observations. It is
  not a fresh LLM experiment or proof that the simulator and grader are complete.

The pilot source predates the UNKNOWN/NOT_DISPATCHED feedback refinement.
Its trajectories and original hash manifest are kept, but its exact earlier
`study.py` was not separately archived. Formal source is preserved exactly.

## Deliverables and publication status

The paper, editable LaTeX, figures, protocol, full traces, source, licenses,
and offline verification script are included in `EpochGate_Recovery_Artifact`.
The ZIP is a local reproduction package, not an anonymized public artifact.
No paper has been submitted or published.

The current target is COMPSAC 2027: full-paper deadline 31 January 2027,
notification 7 April 2027, ten-page full-paper limit and double-blind review.
The seven-page manuscript meets the basic page format and includes AI
disclosure. Its small task set, narrow failure model, and empirical novelty
remain material review concerns; this is not a claim of likely acceptance.

Official venue information:
<https://ieeecompsac.computer.org/2027/information-for-authors/>.
"""
    (WORKSPACE / "EpochGate_UndoBench_Results.md").write_text(report)


def prepare():
    write_report()
    for name in (
        "EpochGate_Recovery_Paper.tex", "EpochGate_Recovery_Paper_Anonymous.tex",
        "EpochGate_Recovery_Paper.pdf", "EpochGate_Recovery_Paper_Anonymous.pdf",
        "EpochGate_UndoBench_Protocol.md", "EpochGate_UndoBench_Results.md",
        "EpochGate_UndoBench_Results.json", "EpochGate_UndoBench_Results.csv",
        "EpochGate_UndoBench_Contract_Audit.json",
    ):
        copy_file(WORKSPACE / name, OUT / name)
    shutil.copytree(WORKSPACE / "EpochGate_Paper_Assets", OUT / "EpochGate_Paper_Assets", dirs_exist_ok=True)
    for root, label in ((FORMAL, "formal"), (PILOT, "pilot")):
        shutil.copytree(root, OUT / "evidence" / label, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    for file in HERE.glob("*.py"):
        copy_file(file, OUT / "EpochGate/experiments/undobench_study" / file.name)
    for name in ("business.py", "common.py", "config.py", "epochgate_agent.py"):
        copy_file(REPO / "experiments/agent_integration" / name,
                  OUT / "EpochGate/experiments/agent_integration" / name)
    shutil.copytree(REPO / "packages/runtime", OUT / "EpochGate/packages/runtime",
                    dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
    for name in ("LICENSE", "LICENSE.md"):
        if (REPO / name).is_file():
            copy_file(REPO / name, OUT / "EpochGate" / name)

    tracked = subprocess.check_output(["git", "-C", str(BENCH), "ls-files", "-z"]).split(b"\0")
    benchmark_files = {}
    for item in tracked:
        if not item:
            continue
        relative = Path(item.decode())
        if relative.parts[0] in ("results", ".github") or relative.name in (".DS_Store",):
            continue
        src = BENCH / relative
        if src.is_file():
            copy_file(src, OUT / "vendor/undobench" / relative)
            benchmark_files[str(relative)] = hashlib.sha256(src.read_bytes()).hexdigest()
    (OUT / "vendor/undobench/SNAPSHOT.json").write_text(json.dumps({
        "upstream_commit": "4a25c4fa0f12bb6c79dc6e0e3a8f31deeb6af21e",
        "omitted": ["results/", ".github/", ".git/"],
        "files": benchmark_files,
    }, indent=2) + "\n")

    import call4agents
    shutil.copytree(Path(call4agents.__file__).parent, OUT / "vendor/call4agents", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    distribution = importlib.metadata.distribution("call4agents")
    for relative in distribution.files or []:
        if "licenses/" in str(relative) or str(relative).endswith("/METADATA"):
            source = distribution.locate_file(relative)
            copy_file(source, OUT / "vendor/call4agents-notices" / relative.name)
    (OUT / "environment-freeze.txt").write_text(subprocess.check_output(
        [sys.executable, "-m", "pip", "freeze"], text=True))
    (OUT / "provenance.json").write_text(json.dumps({
        "python": sys.version,
        "formal_source_frozen": True,
        "pilot_adapter_source_archived": False,
        "pilot_note": "Original pilot transcripts and hashes retained; current adapter is formal revision.",
        "benchmark_commit": "4a25c4fa0f12bb6c79dc6e0e3a8f31deeb6af21e",
        "call4agents_version": importlib.metadata.version("call4agents"),
        "published_or_submitted": False,
    }, indent=2) + "\n")
    make_hashes()
    print(json.dumps({"prepared": str(OUT), "benchmark_source_files": len(benchmark_files)}))


def package_files():
    return sorted(p for p in OUT.rglob("*") if p.is_file()
                  and not any(part in ("__pycache__", ".pytest_cache", ".venv") for part in p.parts)
                  and p.suffix != ".pyc")


def make_hashes():
    hashes = {str(p.relative_to(OUT)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in package_files() if p.name not in (
                  "SHA256SUMS.json", "REPRODUCED.json", "VALIDATION.json",
                  "reproduce.log", "pytest.log")}
    (OUT / "SHA256SUMS.json").write_text(json.dumps(hashes, indent=2) + "\n")


def archive():
    reproduced = json.loads((OUT / "REPRODUCED.json").read_text())
    paper = json.loads((Path("/tmp/epochgate-paper-build-20261204") / "paper-validation.json").read_text())
    tests = (OUT / "pytest.log").read_text()
    assert "8 passed" in tests and "failed" not in tests
    assert reproduced["pass"] and reproduced["replay_pass"] == 144
    assert all(item["pages"] == 7 and item["overfull_boxes"] == 0
               and item["undefined_references"] == 0 for item in paper)
    validation = {
        "pass": True,
        "formal_replays": reproduced["replay_pass"],
        "offline_tests": 8,
        "formal_sources_match": all(reproduced["frozen_source_checks"].values()),
        "paper_layout": paper,
        "scope": "Local offline replay, integrity, mechanism checks, and PDF layout; no human peer review.",
    }
    (OUT / "VALIDATION.json").write_text(json.dumps(validation, indent=2) + "\n")
    files = package_files()
    sys.path.insert(0, str(REPO / "experiments/agent_integration"))
    from config import load_config
    secret = load_config().encode()
    assert len(secret) > 15
    for file in files:
        assert file.name != ".env" and ".env" not in file.suffixes, "Unexpected environment file"
        assert secret not in file.read_bytes(), f"Credential detected in package file: {file.name}"
    make_hashes()
    destination = WORKSPACE / "EpochGate_Recovery_Paper_and_Evidence.zip"
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            archive.write(path, str(Path(OUT.name) / path.relative_to(OUT)))
    with zipfile.ZipFile(destination) as archive:
        assert archive.testzip() is None
    result = {"archive": str(destination), "bytes": destination.stat().st_size,
              "files": len(files), "credential_scan": "passed",
              "sha256": hashlib.sha256(destination.read_bytes()).hexdigest()}
    (WORKSPACE / "EpochGate_Recovery_Delivery.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "archive"))
    args = parser.parse_args()
    prepare() if args.mode == "prepare" else archive()
