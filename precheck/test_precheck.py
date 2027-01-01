"""Unit tests with a fake kubectl. No cluster needed."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import precheck

SERVER = {"clusters": [{"cluster": {"server": "https://127.0.0.1:6443"}}]}
DEPLOYMENT = """\
apiVersion: apps/v1
kind: Deployment
metadata: {name: app, namespace: dev}
spec:
  template:
    metadata: {labels: {app: app}}
    spec: {containers: [{name: app, image: x}]}
"""


# What a bootstrapped cluster answers to each canary.
CANARY_REPLIES = {
    "admission": "ValidatingAdmissionPolicy 'golden-path-deployment-contract' denied",
    "pod-security": 'violates PodSecurity "restricted"',
    "limit-range": "maximum cpu usage per Container is 250m",
}


def canary_rule(obj):
    if obj["kind"] == "Deployment":
        return "admission"
    security = obj["spec"]["containers"][0]["securityContext"]
    return "pod-security" if security.get("privileged") else "limit-range"


class FakeKubectl:
    def __init__(self, rendered=DEPLOYMENT, server=SERVER, replies=None,
                 missing_rule=None, whoami=None):
        self.rendered, self.server = rendered, server
        self.replies = replies or {}
        self.missing_rule = missing_rule
        self.whoami = whoami or (0, json.dumps(
            {"status": {"userInfo": {"username": precheck.ACCOUNT}}}), "")
        self.created = []

    def __call__(self, args, stdin=None):
        if args[0] == "config":
            return 0, json.dumps(self.server), ""
        if "whoami" in args:
            return self.whoami
        if args[0] == "kustomize":
            return 0, self.rendered, ""
        assert "--dry-run=server" in args, args
        obj = json.loads(stdin)
        if obj["metadata"]["generateName"] == "precheck-canary-":
            rule = canary_rule(obj)
            if rule == self.missing_rule:
                return 0, stdin, ""
            return 1, "", CANARY_REPLIES[rule]
        self.created.append(obj)
        return self.replies.get(obj["kind"], (0, stdin, ""))


class PrecheckTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.root = self.tmp / "gitops"
        self.overlay = self.root / "overlay"
        self.overlay.mkdir(parents=True)
        self.write("resources: [app.yaml]\n")
        (self.overlay / "app.yaml").write_text(DEPLOYMENT)

    def write(self, text):
        (self.overlay / "kustomization.yaml").write_text(text)

    def run_check(self, fake=None, overlay="overlay", context="kind-golden-path"):
        return precheck.check(
            self.root, overlay, context, fake or FakeKubectl())

    def assert_error(self, pattern, **kwargs):
        with self.assertRaisesRegex(precheck.CheckError, pattern):
            self.run_check(**kwargs)

    def test_passed_checks_deployment_then_pod_under_new_names(self):
        fake = FakeKubectl()
        self.assertEqual(self.run_check(fake)["verdict"], "passed")
        self.assertEqual([o["kind"] for o in fake.created], ["Deployment", "Pod"])
        self.assertNotIn("name", fake.created[0]["metadata"])

    def test_deployment_rejected(self):
        fake = FakeKubectl(replies={"Deployment": (
            1, "", "ValidatingAdmissionPolicy denied request")})
        result = self.run_check(fake)
        self.assertEqual(result["verdict"], "rejected")
        self.assertEqual(result["violations"][0]["stage"], "Deployment")
        self.assertEqual(len(fake.created), 1)

    def test_pod_rejected_after_deployment_warning(self):
        fake = FakeKubectl(replies={
            "Deployment": (0, json.dumps({"kind": "Deployment", "spec": {
                "template": {"spec": {}}}}), "Warning: would violate PodSecurity"),
            "Pod": (1, "", "forbidden: violates PodSecurity")})
        result = self.run_check(fake)
        self.assertEqual(result["verdict"], "rejected")
        self.assertEqual(result["violations"][0]["stage"], "Pod")
        self.assertTrue(result["warnings"])

    def test_each_missing_rule_is_an_error(self):
        for rule, name in (("admission", "admission policy"),
                           ("pod-security", "Pod Security"),
                           ("limit-range", "LimitRange")):
            with self.subTest(rule):
                fake = FakeKubectl(missing_rule=rule)
                self.assert_error(f"{name} rule is not active", fake=fake)
                self.assertEqual(fake.created, [])

    def test_permission_and_connection_failures_are_errors(self):
        for message in ('User "x" cannot create resource "pods"',
                        "connection refused"):
            with self.subTest(message):
                self.assert_error("dry run failed", fake=FakeKubectl(
                    replies={"Pod": (1, "", message)}))

    def test_context_must_be_local_kind(self):
        self.assert_error("kind", context="prod")
        remote = {"clusters": [{"cluster": {"server": "https://10.0.0.1:6443"}}]}
        self.assert_error("127.0.0.1", fake=FakeKubectl(server=remote))

    def test_only_the_precheck_account_is_accepted(self):
        admin = (0, json.dumps(
            {"status": {"userInfo": {"username": "kubernetes-admin"}}}), "")
        fake = FakeKubectl(whoami=admin)
        self.assert_error("must belong to", fake=fake)
        self.assertEqual(fake.created, [])
        self.assert_error("precheck-kubeconfig", fake=FakeKubectl(
            whoami=(1, "", "error: You must be logged in")))

    def test_kubectl_uses_only_the_given_kubeconfig(self):
        with self.assertRaisesRegex(precheck.CheckError, "precheck-kubeconfig"):
            precheck.kubectl_with(self.tmp / "missing")
        config = self.tmp / "config"
        config.write_text("")
        with mock.patch.object(precheck.subprocess, "run") as run:
            precheck.kubectl_with(config)(["get"])
        self.assertEqual(run.call_args.args[0],
                         ["kubectl", "--kubeconfig", str(config), "get"])
        self.assertEqual(run.call_args.kwargs["input"], "")

    def test_overlay_must_stay_inside_gitops(self):
        self.assert_error("leaves", overlay="..")
        self.assert_error("relative", overlay="/etc")

    def test_symlink_out_is_refused(self):
        (self.tmp / "outside.yaml").write_text(DEPLOYMENT)
        (self.overlay / "link.yaml").symlink_to(self.tmp / "outside.yaml")
        self.write("resources: [link.yaml]\n")
        self.assert_error("leaves")

    def test_remote_and_unsupported_sources_are_refused(self):
        self.write("resources: ['https://example.com/x.yaml']\n")
        self.assert_error("only local")
        self.write("resources: [app.yaml]\nhelmCharts: []\n")
        self.assert_error("unsupported kustomization")

    def test_nothing_to_check_is_an_error(self):
        service = "kind: Service\nmetadata: {namespace: dev}\n"
        self.assert_error("no Deployment", fake=FakeKubectl(rendered=service))
        self.assert_error("no Deployment", fake=FakeKubectl(rendered=""))

    def test_other_workloads_and_namespaces_are_errors(self):
        job = DEPLOYMENT + "---\nkind: Job\nmetadata: {namespace: dev}\n"
        self.assert_error("unsupported kind", fake=FakeKubectl(rendered=job))
        other = DEPLOYMENT.replace("namespace: dev", "namespace: default")
        self.assert_error("namespace dev", fake=FakeKubectl(rendered=other))


if __name__ == "__main__":
    unittest.main()
