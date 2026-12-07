"""Package the read-only source ledgers and write portable audit evidence."""
import hashlib
import json
from zipfile import ZIP_DEFLATED, ZipFile

from run_batch import ROOT, digest
from verify_batch import jsonl, verify


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    summaries = {}
    for batch in ("pilot", "formal"):
        result = verify(batch)
        manifest = ROOT / "scenario_manifest" / f"{batch}.jsonl"
        stamp = json.loads(manifest.with_name(f"{batch}_freeze.json").read_text(encoding="utf8"))
        assert digest(jsonl(manifest)) == stamp["cases_sha256"]
        assert all(sha256(ROOT / path) == frozen for path, frozen in stamp["code_sha256"].items())
        directory = ROOT / batch
        bundle = directory / "ledger_bundle.zip"
        files = sorted((directory / "ledgers").glob("*.sqlite"))
        with ZipFile(bundle, "w", compression=ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path, path.relative_to(directory).as_posix())
        with ZipFile(bundle) as archive:
            assert archive.testzip() is None and len(archive.namelist()) == len(files)
            assert all(hashlib.sha256(archive.read(path.relative_to(directory).as_posix())).hexdigest() == sha256(path)
                       for path in files)
        result.update(freeze_verified=True, archive_sha256=sha256(bundle),
                      exports_sha256={name: sha256(directory / name)
                                      for name in ("results.csv", "journal.jsonl", "effect_events.jsonl")})
        summaries[batch] = result
    (ROOT / "reports/independent_recompute.json").write_text(json.dumps(summaries, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
