#!/usr/bin/env python3
"""Run the acceptance cases against the real kind cluster.

Works on a temporary copy of the GitOps folder, so the repository is not touched.
"""

import shutil
import sys
import tempfile
from pathlib import Path

import yaml

import precheck

OVERLAY = "services/service-a/overlays/dev"
CONTAINER = "/spec/template/spec/containers/0"


def cases(gitops):
    yield "valid overlay", None, "passed"
    fixtures = sorted((gitops / "tests/fixtures/admission-policy/forbidden").glob("*.yaml"))
    if not fixtures:
        sys.exit("no fixtures found")
    for path in fixtures:
        yield path.stem, yaml.safe_load(path.read_text())["patch"], "rejected"
    yield "cpu limit 2 cores", [
        {"op": "replace", "path": f"{CONTAINER}/resources/limits/cpu", "value": "2"}], "rejected"
    yield "privileged", [
        {"op": "add", "path": f"{CONTAINER}/securityContext/privileged", "value": True},
        {"op": "replace", "path": f"{CONTAINER}/securityContext/allowPrivilegeEscalation",
         "value": True}], "rejected"


def main():
    default = Path(__file__).resolve().parents[2] / "golden-path-gitops"
    gitops = Path(sys.argv[1] if len(sys.argv) > 1 else default).resolve()
    failed = 0
    for name, patch, expected in cases(gitops):
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "gitops"
            shutil.copytree(gitops, copy, ignore=shutil.ignore_patterns(".git"))
            if patch:
                file = copy / OVERLAY / "kustomization.yaml"
                doc = yaml.safe_load(file.read_text())
                doc["patches"].append({
                    "target": {"kind": "Deployment", "name": "service-a"},
                    "patch": yaml.safe_dump(patch)})
                file.write_text(yaml.safe_dump(doc))
            try:
                result = precheck.check(copy, OVERLAY)
            except precheck.CheckError as error:
                result = {"verdict": "error", "violations": [], "error": str(error)}
        ok = result["verdict"] == expected
        failed += not ok
        stages = ",".join(v["stage"] for v in result["violations"])
        print(f"{'OK  ' if ok else 'FAIL'} {name}: {result['verdict']} {stages}")
        if not ok:
            print(f"     {result.get('error') or result['violations']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
