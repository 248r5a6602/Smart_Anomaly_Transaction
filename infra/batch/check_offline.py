"""Exercise the real adapter and publication worker against an in-memory object store."""

import base64
import hashlib
import io
import json
import unittest
from types import SimpleNamespace

from infra.batch.worker import PREFIX, RAW_KEY, run


class AlreadyExists(Exception):
    response = {"ResponseMetadata": {"HTTPStatusCode": 412}}


class MemoryStore:
    exceptions = SimpleNamespace(ClientError=AlreadyExists)

    def __init__(self):
        self.objects = {}
        self.fail_features = False

    def get_object(self, Bucket, Key, VersionId):
        assert Bucket == "fixture" and Key == RAW_KEY and VersionId in ("v1", "v2")
        value = f"Time,Amount,Class\n0,3.01,0\n2,40,{int(VersionId == 'v1')}\n".encode()
        return {"Body": io.BytesIO(value), "VersionId": VersionId, "ContentLength": len(value)}

    def put_object(self, Bucket, Key, Body, IfNoneMatch, ChecksumSHA256):
        assert Bucket == "fixture" and IfNoneMatch == "*"
        if Key in self.objects:
            raise AlreadyExists
        if self.fail_features and len(self.objects) == 1:
            raise OSError("simulated interrupted upload")
        data = Body.read()
        assert base64.b64encode(hashlib.sha256(data).digest()).decode() == ChecksumSHA256
        self.objects[Key] = data
        return {"VersionId": "output-v1"}

    def head_object(self, Bucket, Key, ChecksumMode):
        assert Bucket == "fixture" and ChecksumMode == "ENABLED"
        data = self.objects[Key]
        return {"ContentLength": len(data), "VersionId": "output-v1",
                "ChecksumSHA256": base64.b64encode(hashlib.sha256(data).digest()).decode()}


class BatchIntegrationTest(unittest.TestCase):
    def test_publish_retry_and_conflict(self):
        store = MemoryStore()
        manifest_key = f"{PREFIX}/runs/demo/manifest.json"
        store.fail_features = True
        with self.assertRaises(OSError):
            run(store, "fixture", "v1", "demo", "a" * 64)
        self.assertNotIn(manifest_key, store.objects)
        store.fail_features = False
        report = run(store, "fixture", "v1", "demo", "a" * 64)
        self.assertEqual(report["partitions"][0]["rows_written"], 2)
        self.assertEqual(report["partitions"][0]["positive_fraud_labels"], 1)
        self.assertEqual(len(report["publication"]["objects"]), 2)
        self.assertEqual(list(store.objects)[-1], manifest_key)
        committed = store.objects.copy()
        self.assertEqual(json.loads(committed[manifest_key]), report)
        run(store, "fixture", "v1", "demo", "a" * 64)
        self.assertEqual(store.objects, committed)
        with self.assertRaisesRegex(ValueError, "Publication conflict"):
            run(store, "fixture", "v2", "demo", "a" * 64)
        self.assertEqual(store.objects[manifest_key], committed[manifest_key])


if __name__ == "__main__":
    unittest.main()
