"""Exercise the batch worker's object interface with the supplied Credit Card data."""
import base64
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo))
from infra.batch.worker import RAW_KEY, run

raw = repo / "data/raw/creditcard.csv"
receipts = []


class LocalObjects:
    exceptions = SimpleNamespace(ClientError=RuntimeError)

    def get_object(self, Bucket, Key, VersionId):
        assert Key == RAW_KEY
        return {"Body": raw.open("rb"), "VersionId": VersionId, "ContentLength": raw.stat().st_size}

    def put_object(self, Bucket, Key, Body, IfNoneMatch, ChecksumSHA256):
        assert IfNoneMatch == "*" and Key not in [row[0] for row in receipts]
        digest = hashlib.sha256()
        for chunk in iter(lambda: Body.read(1024 * 1024), b""):
            digest.update(chunk)
        assert base64.b64encode(digest.digest()).decode() == ChecksumSHA256
        receipts.append((Key, digest.hexdigest()))
        return {"VersionId": f"local-{len(receipts)}"}


result = run(LocalObjects(), "offline-test", "local-file", "real-local", "0" * 64)
part, = result["partitions"]
assert (part["rows_written"], part["positive_fraud_labels"], part["rejected_rows"]) == (284807, 492, 0)
assert len(receipts) == 3 and receipts[-1][0].endswith("/manifest.json")
for name, artifact in result["publication"]["objects"].items():
    original = repo / "data/processed/m3-verified" / name
    assert hashlib.sha256(original.read_bytes()).hexdigest() == artifact["sha256"]
print("The two batch output files matched the earlier verified M3 files byte-for-byte.")
