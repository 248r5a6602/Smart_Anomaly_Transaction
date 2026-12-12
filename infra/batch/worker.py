"""Run the Credit Card adapter on one versioned S3 input, then publish a verified manifest."""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


RAW_KEY = "raw/credit_card/creditcard.csv"
PREFIX = "derived/credit_card"


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest


def publish_once(s3, bucket, key, path):
    """Create only. Identical content can be safely reused on retries or competing jobs."""
    digest = checksum(path)
    encoded = base64.b64encode(digest.digest()).decode("ascii")
    with path.open("rb") as stream:
        try:
            response = s3.put_object(Bucket=bucket, Key=key, Body=stream, IfNoneMatch="*", ChecksumSHA256=encoded)
        except s3.exceptions.ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
                raise
            response = s3.head_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED")
            if response.get("ChecksumSHA256") != encoded or response["ContentLength"] != path.stat().st_size:
                raise ValueError(f"Publication conflict at {key}") from error
    version = response.get("VersionId")
    if not version or version == "null":
        raise ValueError("A versioned output bucket is required")
    return {"key": key, "version_id": version, "sha256": digest.hexdigest(), "bytes": path.stat().st_size}


def run(s3, bucket, version, run_id, image_digest):
    if not version or version == "null" or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id):
        raise ValueError("Provide a non-null input version and a run ID of 1–64 letters, digits, underscores or dashes")
    if not re.fullmatch(r"[a-f0-9]{64}", image_digest):
        raise ValueError("A pinned batch image digest is required")
    root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory() as temp:
        raw, output = Path(temp) / "raw", Path(temp) / "output"
        raw.mkdir()
        input_path = raw / "creditcard.csv"
        response = s3.get_object(Bucket=bucket, Key=RAW_KEY, VersionId=version)
        with closing(response["Body"]) as body, input_path.open("xb") as stream:
            if response.get("VersionId") != version:
                raise ValueError("S3 returned an unexpected input version")
            shutil.copyfileobj(body, stream)
        if input_path.stat().st_size != response["ContentLength"]:
            raise ValueError("Incomplete input object")
        subprocess.run([sys.executable, "-m", "src.ingest_transactions", "--source", "credit_card",
                        "--raw", str(raw), "--output", str(output)], cwd=root, check=True)
        environment = os.environ.copy()
        environment.pop("PYTHONOPTIMIZE", None)  # The existing artifact verifier uses assertions.
        subprocess.run([sys.executable, "-m", "src.verify_ingestion", str(output)], cwd=root,
                       env=environment, check=True)
        manifest_path = output / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        partition, = manifest["partitions"]
        objects = {}
        for filename in (partition["canonical"], partition["features"]):
            file_path = output / filename
            object_key = f"{PREFIX}/objects/{checksum(file_path).hexdigest()}.parquet"
            objects[filename] = publish_once(s3, bucket, object_key, file_path)
        manifest["publication"] = {
            "run_id": run_id, "image_digest": image_digest, "bucket": bucket,
            "input_key": RAW_KEY, "input_version": version, "objects": objects,
        }
        manifest_path.write_bytes(json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8"))
        published = publish_once(s3, bucket, f"{PREFIX}/runs/{run_id}/manifest.json", manifest_path)
        print(json.dumps({"rows": partition["rows_written"], "manifest": published}), flush=True)
        return manifest


if __name__ == "__main__":
    import boto3

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-version", required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    run(boto3.client("s3"), os.environ["DATA_BUCKET"], args.input_version, args.run_id,
        os.environ["BATCH_IMAGE_DIGEST"])
