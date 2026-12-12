"""Check CloudFormation references and start the artifact loader from the image file list."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "infra"


class TemplateLoader(yaml.SafeLoader):
    pass


def intrinsic(loader, tag, node):
    name = {"Ref": "Ref", "GetAtt": "Fn::GetAtt", "Sub": "Fn::Sub"}[tag]
    return {name: loader.construct_scalar(node)}


TemplateLoader.add_multi_constructor("!", intrinsic)


def validate_references(template):
    symbols = {"AWS::Partition", "AWS::Region"} | template["Resources"].keys() | template.get("Parameters", {}).keys()

    def check(node):
        if isinstance(node, dict):
            for key, value in node.items():
                references = []
                if key in ("Ref", "Fn::GetAtt"):
                    references = [value]
                elif key == "Fn::Sub":
                    references = re.findall(r"\$\{([^}]+)\}", value)
                for reference in references:
                    if reference.split(".")[0] not in symbols:
                        raise ValueError("Unresolved CloudFormation reference: " + reference)
                check(value)
        elif isinstance(node, list):
            for item in node:
                check(item)

    check(template)


def inspect_templates():
    storage, service = [yaml.load((HERE / file).read_text(), TemplateLoader)
                        for file in ("storage.yaml", "service.yaml")]
    for template in (storage, service):
        validate_references(template)
    bucket = storage["Resources"]["Releases"]["Properties"]
    assert all(bucket["PublicAccessBlockConfiguration"].values())
    assert bucket["VersioningConfiguration"]["Status"] == "Enabled"
    assert bucket["BucketEncryption"]
    resources = service["Resources"]
    host = resources["Host"]["Properties"]
    assert not host["NetworkInterfaces"][0]["AssociatePublicIpAddress"]
    assert not resources["HostGroup"]["Properties"].get("SecurityGroupIngress")
    assert resources["ReviewVolume"]["Properties"]["Encrypted"]
    assert resources["ReviewVolume"]["DeletionPolicy"] == "Retain"
    association = resources["Install"]["Properties"]
    script = association["Parameters"]["commands"][0]["Fn::Sub"]
    for fragment in ("sha256sum --check", "--version-id", "127.0.0.1:8000:8000",
                     "--cap-drop ALL", "--read-only", "/var/lib/smart-anomaly"):
        assert fragment in script, fragment
    assert resources["HealthAlarm"]["Properties"]["AlarmActions"]
    assert resources["ReviewSession"]["Properties"]["Content"]["properties"]["portNumber"] == "8000"
    print("Passed template parsing, reference resolution and private-service configuration checks.")
    return script


def verify_serving_files():
    # This project uses only a default deny, exact file exceptions and dashboard/**.
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    assert lines[0] == "**"
    with tempfile.TemporaryDirectory(prefix="review-image-check-") as tmp:
        staged = Path(tmp)
        for rule in lines[1:]:
            assert rule.startswith("!")
            name = rule[1:]
            if name == "dashboard/**":
                shutil.copytree(ROOT / "dashboard", staged / "dashboard")
                continue
            assert "*" not in name and "?" not in name
            target = staged / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, target)
        assert not (staged / "data").exists()
        env = {**os.environ, "SMART_ANOMALY_STATE_DIR": str(staged / "state"), "PYTHONDONTWRITEBYTECODE": "1"}
        env.pop("PYTHONPATH", None)
        subprocess.run([sys.executable, "-c", """
from src.local_api import IntelligenceAPI, ROOT
from pathlib import Path
assert ROOT == Path.cwd()
api = IntelligenceAPI(ROOT)
assert api.get('/health')['models_loaded'] == 5
assert api.get('/v1/operations/cases')['cases']
assert len(api.get('/v1/forecast')['predictions']) == 14
assert len(api.get('/v1/forecast/backtest')['predictions']) == 112
print('Loaded five models, the historical review queue and the forecast tables from staged image inputs.')
"""], cwd=staged, env=env, check=True)


if __name__ == "__main__":
    script = inspect_templates()
    if len(sys.argv) == 3 and sys.argv[1] == "--bash":
        subprocess.run([sys.argv[2], "-n"], input=script.encode("utf-8"), check=True)
        print("Passed Bash syntax check for the installation script.")
    elif len(sys.argv) != 1:
        raise SystemExit("Usage: python infra/check_offline.py [--bash PATH_TO_BASH]")
    verify_serving_files()
