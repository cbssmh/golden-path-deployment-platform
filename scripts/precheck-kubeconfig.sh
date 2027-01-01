#!/usr/bin/env bash
# Writes a kubeconfig holding only a one-hour token of the precheck account.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT_DIR}/scripts/load-config.sh"
context="kind-${CLUSTER_NAME}"
target="${HOME}/.kube/golden-path-precheck"

# An old token must not stay behind if the rule cannot be confirmed.
rm -f "${target}"
"${ROOT_DIR}/bootstrap/precheck/verify.sh"

cluster_field() {
  kubectl config view --raw --flatten --minify --context "${context}" \
    -o "jsonpath={.clusters[0].cluster.$1}"
}
server="$(cluster_field server)"
authority="$(cluster_field certificate-authority-data)"
[[ -n "${server}" && -n "${authority}" ]]
token="$(kubectl --context "${context}" -n dev create token precheck --duration=1h)"

umask 077
mkdir -p "${HOME}/.kube"
temporary="$(mktemp "${target}.XXXXXX")"
trap 'rm -f "${temporary}"' EXIT
cat >"${temporary}" <<CONFIG
apiVersion: v1
kind: Config
current-context: ${context}
clusters:
  - name: ${context}
    cluster:
      server: ${server}
      certificate-authority-data: ${authority}
users:
  - name: precheck
    user:
      token: ${token}
contexts:
  - name: ${context}
    context:
      cluster: ${context}
      user: precheck
      namespace: dev
CONFIG
mv "${temporary}" "${target}"
echo "Wrote ${target} (token valid for one hour)."
