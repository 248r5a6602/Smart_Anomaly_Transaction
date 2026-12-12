"""Package the local serving artifacts and project source for a private handover."""

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]


def release_files():
    entries = {}

    def include(path, name=None):
        entries[name or path.relative_to(ROOT).as_posix()] = path

    for name in ("README.md", "START_HERE.md", "START_DASHBOARD.cmd", "launch_dashboard.py",
                 "requirements.txt", ".gitignore", "Dockerfile", ".dockerignore",
                 "tools/package_demo.py", "tools/review_store.py"):
        include(ROOT / name)
    for pattern in ("docs/*.md", "dashboard/*.html", "dashboard/*.js", "dashboard/*.css",
                    "src/*.py", "tests/test_*.py", "infra/**/*.md", "infra/**/*.yaml",
                    "infra/**/*.json", "infra/**/*.py", "infra/**/*.sh", "infra/**/*.txt",
                    "infra/**/Dockerfile", "infra/**/Dockerfile.dockerignore"):
        for path in ROOT.glob(pattern):
            include(path)
    evidence = "evidence/ingestion_manifest.json"
    original = ROOT / "data/processed/m3-verified/manifest.json"
    include(original if original.is_file() else ROOT / evidence, evidence)
    runs = ROOT / "models/runs"
    for run in ("m1-first", "m4-paysim", "m4-ieee", "m5-credit-card-verified", "m5-retail-verified"):
        for filename in ("model.pkl", "report.json"):
            include(runs / run / filename)
    for filename in ("report.json", "daily_history.csv", "seven_day_forecast.csv", "holdout_predictions.csv"):
        include(runs / "m6-retail" / filename)
    include(runs / "m7/explanations.json")
    return entries


def add_bytes(archive, name, data):
    info = ZipInfo(name)
    info.external_attr = 0o100644 << 16
    archive.writestr(info, data, compress_type=ZIP_DEFLATED)


def build(destination):
    entries = release_files()
    hashes = {}
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".zip", delete=False) as temp:
        temporary = Path(temp.name)
    try:
        with ZipFile(temporary, "w") as archive:
            for name, path in sorted(entries.items()):
                data = path.read_bytes()
                add_bytes(archive, name, data)
                hashes[name] = hashlib.sha256(data).hexdigest()
            manifest = {"release": "M10", "sha256": hashes}
            add_bytes(archive, "release-manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    print(f"Packaged {len(entries)} files plus the integrity manifest: {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination.resolve())
