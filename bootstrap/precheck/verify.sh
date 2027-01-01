#!/usr/bin/env bash
# Fails unless a real (not dry run) create by the precheck account is refused.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT_DIR}/scripts/load-config.sh"
context="kind-${CLUSTER_NAME}"

canary='{"apiVersion":"v1","kind":"Pod",
"metadata":{"generateName":"precheck-canary-","namespace":"dev"},
"spec":{"securityContext":{"runAsNonRoot":true,"runAsUser":10001,
"seccompProfile":{"type":"RuntimeDefault"}},
"containers":[{"name":"canary","image":"ghcr.io/cbssmh/precheck-canary:latest",
"securityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]}},
"resources":{"requests":{"cpu":"10m","memory":"16Mi"},
"limits":{"cpu":"50m","memory":"32Mi"}}}]}}'

# A new admission policy takes a few seconds to become active.
for _ in $(seq 30); do
  if output="$(printf '%s' "${canary}" | kubectl --context "${context}" \
    --as=system:serviceaccount:dev:precheck create -f - -o name 2>&1)"; then
    # The rule is not active, so the object really exists: remove it.
    kubectl --context "${context}" -n dev delete "${output}" \
      --grace-period=0 --force >/dev/null 2>&1 ||
      echo "WARNING: could not delete ${output} in namespace dev." >&2
  elif [[ "${output}" == *precheck-dry-run-only* ]]; then
    echo "PASS: the precheck account can only send dry runs."
    exit 0
  fi
  sleep 2
done
echo "FAIL: cannot confirm the dry-run-only rule. Last answer: ${output}" >&2
exit 1
