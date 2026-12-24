#!/usr/bin/env bash
# Sends broken changes to the cluster as server-side dry runs. Nothing is saved.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=/dev/null
source "${ROOT_DIR}/scripts/load-config.sh"

fixtures="${ROOT_DIR}/${GITOPS_LOCAL_PATH}/tests/fixtures/admission-policy/forbidden"
if [[ ! -d "${fixtures}" ]]; then
  echo "FAIL: clone golden-path-gitops next to this repository first." >&2
  exit 1
fi
kubectl config current-context | grep -Fx "kind-${CLUSTER_NAME}" >/dev/null

try_patch() {
  kubectl patch deployment "${SERVICE_A_NAME}" -n "${SERVICE_A_NAMESPACE}" \
    --type=json --patch "$1" --dry-run=server 2>&1
}

failed=0
for fixture in "${fixtures}"/*.yaml; do
  name="$(basename "${fixture}" .yaml)"
  patch="$(ruby -ryaml -rjson -e 'puts JSON.generate(YAML.load_file(ARGV[0]).fetch("patch"))' "${fixture}")"
  if output="$(try_patch "${patch}")"; then
    echo "FAIL: ${name} was accepted."
    failed=1
  elif [[ "${output}" == *golden-path-deployment-contract* ]]; then
    echo "BLOCKED: ${name}"
    echo "  ${output##*denied request: }"
  else
    echo "FAIL: ${name} was rejected for another reason: ${output}"
    failed=1
  fi
done

if output="$(try_patch '[{"op":"replace","path":"/spec/replicas","value":2}]')"; then
  echo "ALLOWED: a valid change (2 replicas)"
else
  echo "FAIL: a valid change was rejected: ${output}"
  failed=1
fi

exit "${failed}"
