#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT_DIR}/scripts/load-config.sh"

kubectl --context "kind-${CLUSTER_NAME}" apply \
  -f "${ROOT_DIR}/bootstrap/precheck/account.yaml"
"${ROOT_DIR}/bootstrap/precheck/verify.sh"
