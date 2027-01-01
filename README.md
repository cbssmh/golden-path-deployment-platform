# Golden Path Deployment Platform

<!-- markdownlint-disable MD013 -->

For developers deploying to Kubernetes for the first time: **risky settings are
rejected with a reason, and only valid ones get deployed.**

It builds a local [kind](https://kind.sigs.k8s.io/) cluster, installs Argo CD,
and deploys a small example service from
[golden-path-gitops](https://github.com/cbssmh/golden-path-gitops).
Everything runs on your machine and costs nothing.

## Quick start

Needs Docker (running), kind, kubectl, make, git, curl, ruby, and shasum.

```bash
git clone https://github.com/cbssmh/golden-path-deployment-platform
git clone https://github.com/cbssmh/golden-path-gitops
cd golden-path-deployment-platform
make bootstrap   # create the cluster and deploy
make demo        # send broken changes and watch them get rejected
make destroy     # delete the cluster
```

## What gets rejected

| Rule | Why |
| --- | --- |
| Image pinned by `@sha256` digest | A tag can change under you |
| Image from `ghcr.io/cbssmh/` | Only the approved registry |
| Own ServiceAccount, no token mounted | A broken app cannot call the cluster API |
| Read-only root filesystem | Harder to tamper with a running container |
| Readiness and liveness probes | Traffic goes only to working containers |
| CPU and memory requests and limits | One app cannot starve the others |
| 1 to 4 replicas | Stays within the namespace budget |

A rejection may name only the first broken rule, so you can hit another one
after fixing it.

## Check a change before pushing

`precheck/` asks the cluster whether an overlay of `golden-path-gitops` would be
accepted, without saving anything.

```bash
make precheck-kubeconfig   # one-hour token for a dry-run-only account
/tmp/precheck-venv/bin/python precheck/precheck.py services/service-a/overlays/dev
```

The result is `passed`, `rejected` or `error`. The Python setup is described
under Development.

### From Claude Code

The same check is available as an MCP tool, `check_deployment`.

```bash
python3 -m venv ~/.venvs/golden-path-precheck
~/.venvs/golden-path-precheck/bin/pip install --require-hashes \
  -r precheck/requirements.txt
make precheck-kubeconfig
claude mcp add --scope user golden-path-precheck -- \
  "$HOME/.venvs/golden-path-precheck/bin/python" "$PWD/precheck/mcp_server.py"
claude mcp list
```

The server reads `../golden-path-gitops`. The tool can only choose which `dev`
overlay to check, and the token expires after one hour.

Why it is built this way, and what it does not cover:
[pre-deploy check design](docs/precheck-design.md).

## How it works

```mermaid
flowchart LR
  G[GitOps tag] --> A[Argo CD]
  A --> P[AppProject limits]
  P --> V[Admission rules]
  V --> S[Service running]
```

## Development

The unit tests in `precheck/` need Python 3 with PyYAML. The MCP tests are
skipped unless `precheck/requirements.txt` is also installed:

```bash
python3 -m venv /tmp/precheck-venv
/tmp/precheck-venv/bin/pip install PyYAML==6.0.3
PATH="/tmp/precheck-venv/bin:$PATH" make ci
```

`make ci` runs the checks. See [security boundaries](docs/security.md) for what
this does not protect against.
