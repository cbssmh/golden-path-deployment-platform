#!/usr/bin/env python3
"""Check a GitOps overlay against the local cluster's rules before pushing it.

Only server-side dry runs are used, so nothing is saved. When in doubt the
result is an error, never "passed". The cluster is reached only as the precheck
account, through the file written by "make precheck-kubeconfig".

Exit codes: 0 passed, 1 rejected, 2 could not check.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import yaml

NAMESPACE = "dev"
DEFAULT_CONTEXT = "kind-golden-path"
TIMEOUT_SECONDS = 30
ACCOUNT = f"system:serviceaccount:{NAMESPACE}:precheck"
MESSAGE_LIMIT = 1000
ALLOWED_KINDS = {"Deployment", "Service", "ConfigMap"}
KUSTOMIZATION_NAMES = ("kustomization.yaml", "kustomization.yml", "Kustomization")
# Anything not listed here (generators, Helm, plugins...) is refused.
KUSTOMIZATION_KEYS = {
    "apiVersion", "kind", "metadata", "namespace", "resources", "patches",
    "images", "replicas", "labels", "commonLabels", "commonAnnotations",
}
# kubectl messages that mean "a rule said no", as opposed to "could not ask".
REJECTION_MARKERS = (
    "ValidatingAdmissionPolicy", "violates PodSecurity", "maximum cpu",
    "maximum memory", "minimum cpu", "minimum memory", "exceeded quota",
    "failed quota", " is invalid:", "strict decoding error",
    "error looking up service account",
)
NOT_CHECKED = [
    "total usage of all replicas",
    "Service and ConfigMap objects",
    "changes to immutable fields of an existing Deployment",
    "Argo CD AppProject limits",
    "whether the containers actually start",
    "differences between this kustomize and the one in Argo CD",
]
CANARY_IMAGE = "ghcr.io/cbssmh/precheck-canary"


class CheckError(Exception):
    """The overlay could not be checked."""


def kubeconfig_path():
    return Path.home() / ".kube" / "golden-path-precheck"


def kubectl_with(kubeconfig):
    """A kubectl runner that uses this kubeconfig only, never the default one."""
    if not Path(kubeconfig).is_file():
        raise CheckError("no precheck kubeconfig, run 'make precheck-kubeconfig'")

    def run_kubectl(args, stdin=None):
        try:
            # input="" keeps kubectl from waiting at a username prompt.
            done = subprocess.run(
                ["kubectl", "--kubeconfig", str(kubeconfig), *args],
                input=stdin or "", capture_output=True, text=True,
                timeout=TIMEOUT_SECONDS, check=False,
            )
        except FileNotFoundError:
            raise CheckError("kubectl is not installed") from None
        except subprocess.TimeoutExpired:
            raise CheckError("kubectl timed out; is the cluster running?") from None
        return done.returncode, done.stdout, done.stderr

    return run_kubectl


def short(text):
    return text.strip()[:MESSAGE_LIMIT]


def inside(path, root):
    resolved = path.resolve()
    if resolved != root and root not in resolved.parents:
        raise CheckError(f"path leaves the GitOps folder: {path.name}")
    return resolved


def check_sources(directory, root, seen=None):
    """Follow every kustomization reference; all must be local and inside root."""
    seen = set() if seen is None else seen
    directory = inside(directory, root)
    if directory in seen:
        return
    seen.add(directory)
    files = [directory / n for n in KUSTOMIZATION_NAMES if (directory / n).is_file()]
    if len(files) != 1:
        raise CheckError(f"expected one kustomization file in: {directory.name}")
    try:
        doc = yaml.safe_load(inside(files[0], root).read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError):
        raise CheckError(f"cannot read kustomization in: {directory.name}") from None
    if not isinstance(doc, dict):
        raise CheckError(f"empty kustomization in: {directory.name}")
    unknown = sorted(str(k) for k in set(doc) - KUSTOMIZATION_KEYS)
    if unknown:
        raise CheckError(f"unsupported kustomization keys: {', '.join(unknown)}")

    references = list(doc.get("resources") or [])
    for patch in doc.get("patches") or []:
        if isinstance(patch, dict) and "path" in patch:
            references.append(patch["path"])
    for reference in references:
        target = directory / str(reference)
        if not target.exists():
            raise CheckError(f"only local files are supported, not found: {reference}")
        if target.is_dir():
            check_sources(target, root, seen)
        else:
            inside(target, root)


def check_cluster(kubectl, context):
    if not context.startswith("kind-"):
        raise CheckError("only kind-* contexts are allowed")
    code, out, err = kubectl(
        ["config", "view", "--minify", "--context", context, "-o", "json"])
    if code != 0:
        raise CheckError(f"cannot read context {context}: {short(err)}")
    try:
        server = json.loads(out)["clusters"][0]["cluster"]["server"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise CheckError(f"cannot find the API server of {context}") from None
    if urlparse(server).hostname != "127.0.0.1":
        raise CheckError("the API server is not on 127.0.0.1")


def check_identity(kubectl, context):
    code, out, err = kubectl(
        ["--context", context, "auth", "whoami", "-o", "json"])
    if code != 0:
        raise CheckError(
            "cannot sign in to the cluster (is it running, or has the token "
            f"expired? run 'make precheck-kubeconfig'): {short(err)}")
    try:
        name = json.loads(out)["status"]["userInfo"]["username"]
    except (ValueError, KeyError, TypeError):
        raise CheckError("cannot read the signed-in account") from None
    if name != ACCOUNT:
        raise CheckError(f"the kubeconfig must belong to {ACCOUNT}, not {name}")


def dry_run_create(kubectl, context, manifest):
    return kubectl(
        ["--context", context, "create", "-f", "-", "--dry-run=server",
         "--validate=strict", "-o", "json"],
        json.dumps(manifest),
    )


def canaries():
    """Objects that a correctly bootstrapped cluster must reject, and why."""
    def pod(cpu, privileged):
        security = {"privileged": True} if privileged else {
            "allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}
        return {
            "apiVersion": "v1", "kind": "Pod",
            "metadata": {"generateName": "precheck-canary-", "namespace": NAMESPACE},
            "spec": {
                "securityContext": {
                    "runAsNonRoot": True, "runAsUser": 10001,
                    "seccompProfile": {"type": "RuntimeDefault"}},
                "containers": [{
                    "name": "canary", "image": f"{CANARY_IMAGE}:latest",
                    "securityContext": security,
                    "resources": {
                        "requests": {"cpu": "10m", "memory": "16Mi"},
                        "limits": {"cpu": cpu, "memory": "32Mi"}},
                }],
            },
        }

    labels = {"app": "precheck-canary"}
    deployment = {
        "apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": {"generateName": "precheck-canary-", "namespace": NAMESPACE},
        "spec": {
            "selector": {"matchLabels": labels},
            "template": {
                "metadata": {"labels": labels},
                "spec": {"containers": [
                    {"name": "canary", "image": f"{CANARY_IMAGE}:latest"}]},
            },
        },
    }
    return [
        ("admission policy", deployment, "golden-path-deployment-contract"),
        ("Pod Security", pod("50m", True), "violates PodSecurity"),
        ("LimitRange", pod("100", False), "maximum cpu"),
    ]


def check_rules_installed(kubectl, context):
    for name, manifest, expected in canaries():
        code, _, err = dry_run_create(kubectl, context, manifest)
        if code == 0 or expected not in err:
            detail = "a bad object was accepted" if code == 0 else short(err)
            raise CheckError(
                f"{name} rule is not active, run 'make bootstrap': {detail}")


def parse_objects(text):
    decoder, objects, index = json.JSONDecoder(), [], 0
    while index < len(text):
        if text[index].isspace():
            index += 1
            continue
        value, index = decoder.raw_decode(text, index)
        objects.extend(value["items"] if value.get("kind") == "List" else [value])
    return objects


def render(kubectl, overlay):
    code, out, err = kubectl(["kustomize", str(overlay)])
    if code != 0:
        raise CheckError(f"kustomize failed: {short(err)}")
    try:
        objects = [o for o in yaml.safe_load_all(out) if o]
        json.dumps(objects)
    except (yaml.YAMLError, TypeError, ValueError):
        raise CheckError("cannot read the rendered manifests") from None

    for obj in objects:
        kind = obj.get("kind") if isinstance(obj, dict) else None
        if kind not in ALLOWED_KINDS:
            raise CheckError(f"unsupported kind: {kind}")
        if (obj.get("metadata") or {}).get("namespace") != NAMESPACE:
            raise CheckError(f"every object must be in namespace {NAMESPACE}")
    deployments = [o for o in objects if o["kind"] == "Deployment"]
    if not deployments:
        raise CheckError("the overlay has no Deployment, nothing was checked")
    return deployments


def ask(kubectl, context, manifest, stage, target, result):
    """Dry-run one object. Return the server's copy, or None if rejected."""
    code, out, err = dry_run_create(kubectl, context, manifest)
    if code == 0:
        result["warnings"].extend(
            short(line) for line in err.splitlines() if line.startswith("Warning:"))
        created = parse_objects(out)
        if len(created) != 1:
            raise CheckError("unexpected answer from kubectl")
        return created[0]
    if "cannot create resource" in err or not any(m in err for m in REJECTION_MARKERS):
        raise CheckError(f"{stage} dry run failed: {short(err)}")
    result["violations"].append(
        {"stage": stage, "target": target, "message": short(err)})
    return None


def check(gitops, overlay, context=DEFAULT_CONTEXT, kubectl=None):
    root = Path(gitops).resolve()
    if not root.is_dir():
        raise CheckError("GitOps folder not found")
    if Path(overlay).is_absolute():
        raise CheckError("overlay must be relative to the GitOps folder")
    directory = inside(root / overlay, root)
    if not directory.is_dir():
        raise CheckError(f"overlay not found: {overlay}")
    check_sources(directory, root)
    kubectl = kubectl or kubectl_with(kubeconfig_path())
    check_cluster(kubectl, context)
    check_identity(kubectl, context)
    check_rules_installed(kubectl, context)

    result = {"verdict": "passed", "violations": [], "warnings": [],
              "not_checked": NOT_CHECKED, "context": context}
    for deployment in render(kubectl, directory):
        target = deployment["metadata"]["name"]
        # A new name validates exactly this manifest, not a merge with the live one.
        deployment["metadata"].pop("name")
        deployment["metadata"]["generateName"] = "precheck-"
        created = ask(kubectl, context, deployment, "Deployment", target, result)
        if created is None:
            continue
        template = created["spec"]["template"]
        metadata = template.get("metadata") or {}
        pod = {
            "apiVersion": "v1", "kind": "Pod",
            "metadata": {
                "generateName": "precheck-", "namespace": NAMESPACE,
                "labels": metadata.get("labels") or {},
                "annotations": metadata.get("annotations") or {}},
            "spec": template["spec"],
        }
        ask(kubectl, context, pod, "Pod", target, result)

    if result["violations"]:
        result["verdict"] = "rejected"
        result["note"] = ("A message may name only the first broken rule. "
                          "Fix it and check again.")
    return result


def evaluate(gitops, overlay, context=DEFAULT_CONTEXT):
    """Like check(), but every failure becomes an "error" verdict."""
    try:
        return check(gitops, overlay, context)
    except CheckError as error:
        return {"verdict": "error", "error": str(error)}
    except Exception as error:  # never let a bug look like a verdict
        return {"verdict": "error", "error": f"internal: {type(error).__name__}"}


def default_gitops():
    return Path(__file__).resolve().parents[2] / "golden-path-gitops"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("overlay", help="path inside the GitOps folder")
    parser.add_argument("--gitops", default=default_gitops())
    parser.add_argument("--context", default=DEFAULT_CONTEXT)
    args = parser.parse_args(argv)
    result = evaluate(args.gitops, args.overlay, args.context)
    print(json.dumps(result, indent=2))
    return {"passed": 0, "rejected": 1}.get(result["verdict"], 2)


if __name__ == "__main__":
    sys.exit(main())
