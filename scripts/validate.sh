#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT_DIR}/scripts/load-config.sh"

[[ "${SERVICE_A_IMAGE_DIGEST}" == sha256:* ]]
ruby "${ROOT_DIR}/tests/static/test-trust-boundary.rb"
grep -F "image: ${KIND_NODE_IMAGE}" "${ROOT_DIR}/bootstrap/kind/cluster-config.yaml" >/dev/null

gitops="${ROOT_DIR}/${GITOPS_LOCAL_PATH}"
if [[ -d "${gitops}" ]]; then
  for path in applications/root environments/dev platform/admission/dev \
    platform/resource-governance/dev platform/service-accounts/service-a \
    services/service-a/overlays/dev; do
    kubectl kustomize "${gitops}/${path}" >/dev/null
  done
  grep -F "${SERVICE_A_IMAGE_DIGEST}" "${gitops}/services/service-a/base/deployment.yaml" >/dev/null
  echo "PASS: GitOps manifests render and use the configured image."
elif [[ -n "${CI:-}" ]]; then
  echo "FAIL: CI requires the GitOps repository at ${GITOPS_LOCAL_PATH}." >&2
  exit 1
else
  echo "SKIP: local GitOps repository not found at ${GITOPS_LOCAL_PATH}."
fi
echo "PASS: platform validation completed."
