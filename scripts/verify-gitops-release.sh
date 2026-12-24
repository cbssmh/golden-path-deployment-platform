#!/usr/bin/env bash
# The configured GitOps tag must be annotated and point to the recorded commit.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT_DIR}/scripts/load-config.sh"

if [[ ! "${GITOPS_COMMIT}" =~ ^[0-9a-f]{40}$ ]]; then
  echo "FAIL: GITOPS_COMMIT must be a full commit SHA." >&2
  exit 1
fi
tag_ref="refs/tags/${GITOPS_TARGET_REVISION}"
remote_commit="$(git ls-remote --tags "${GITOPS_REPOSITORY_URL}" "${tag_ref}^{}" | awk '{print $1}')"
if [[ "${remote_commit}" != "${GITOPS_COMMIT}" ]]; then
  echo "FAIL: annotated tag ${GITOPS_TARGET_REVISION} is missing or does not point to ${GITOPS_COMMIT}." >&2
  exit 1
fi
echo "PASS: GitOps ${GITOPS_TARGET_REVISION} points to the recorded commit."
