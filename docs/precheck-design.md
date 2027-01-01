# Pre-deploy check: design

<!-- markdownlint-disable MD013 -->

Status: implemented in `precheck/`. Last updated 2027-01-01.

## Problem

In this GitOps setup a developer learns that a change breaks a cluster rule
only after pushing it, when Argo CD tries to apply it.

**Goal:** before a push, ask the local cluster whether an overlay would be
accepted, and say why if it would not.

**Non-goals:** deploying, fixing, deleting, changing rules, reading Argo CD
status, and any cluster other than local kind.

**Principles:**

- Nothing is saved to the cluster.
- The rules are not copied into code. The cluster that enforces them is asked.
- When in doubt the answer is `error`, never `passed`.

## Design

```text
person ──> CLI (precheck.py) ─────┐
                                  ├──> check ──kubectl──> kind, namespace dev
AI agent ──stdio──> MCP server ───┘      └─ renders the overlay with kustomize
```

One check runs these steps. A failure in steps 1 to 4 ends it with `error`.

1. Every kustomization reference is a local file inside the GitOps folder.
2. The context is `kind-*`, its server is `127.0.0.1`, and the signed-in user
   is the precheck account.
3. Three deliberately bad objects are each rejected for the expected reason, so
   a cluster without the rules cannot produce a `passed`.
4. The rendered overlay has a Deployment, only known kinds, and only namespace
   `dev`.
5. Each Deployment is sent as a server dry run. If it is accepted, so is a Pod
   built from its template.

The result is `passed`, `rejected` or `error` (CLI exit code 0, 1 or 2), with
the violation messages and a list of what was not checked.

The MCP server offers one tool, `check_deployment(overlay)`. It accepts only
`services/<name>/overlays/dev`, runs one check at a time and at most 20 per
minute. The GitOps folder and the cluster are not tool inputs.

## Decisions

### 1. Dry run the Deployment and also its Pod

- **Context:** Pod Security enforcement and LimitRange act on Pods. A Deployment
  that breaks them can still be accepted, and fails later.
- **Decision:** after the Deployment dry run, dry run a Pod built from the
  template the server returned.
- **Alternative:** check only the Deployment and treat warnings as rejections.
  It needs less permission but misses the CPU and memory limits.
- **Cost:** the account needs permission to create Pods, which led to
  decision 3. The built Pod is close to, but not the same as, the one a
  controller would create.

### 2. A CLI at the core, MCP as a thin adapter

- **Context:** both a person and an AI agent should be able to run the check.
- **Decision:** all logic is in `precheck.py`. `mcp_server.py` only validates
  input, limits calls and returns the result.
- **Alternative:** put the logic in the MCP server (no use without an AI
  client), or give the agent a general `kubectl` tool (far wider than needed).
- **Cost:** the MCP server brings its own dependencies, pinned with hashes in
  `precheck/requirements.txt`.

### 3. A separate account that may only send dry runs

- **Context:** with only `create` on Deployments and Pods, the account could
  still create a real Pod. A test did create one from `nginx:latest`, because
  the image rule applies only to Deployments. RBAC cannot express "dry run
  only".
- **Decision:** a ValidatingAdmissionPolicy denies every create, update or
  delete by this account unless the request is a dry run.
- **Alternative:** use the administrator kubeconfig and rely on the code always
  adding `--dry-run=server`. One bug would change the cluster.
- **Cost:** the token must be issued again every hour. The policy is installed
  by `make bootstrap`, not Argo CD, so it is not restored automatically. The
  token is not issued while the policy is missing.

## Security

| Concern | Control |
| --- | --- |
| The check changes the cluster | Own account, dry runs only (decision 3) |
| A stolen or old token | Valid for one hour, file readable by the owner only |
| A wrong cluster | Only `kind-*` on `127.0.0.1` |
| Reading files outside GitOps | Resolved paths must stay inside the folder |
| The tool is given other targets | Fixed input pattern, fixed folder and cluster |

These controls limit **the check and the tool, not the AI agent**. An agent that
can run shell commands on the same computer can run `kubectl` with the
administrator kubeconfig. Restricting the agent is a setting of the agent's
client and is outside this project.

## Verification

| What | Where |
| --- | --- |
| 12 cases: 1 valid and 11 that must be rejected for the expected reason | kind, as the precheck account |
| The account cannot list Pods | kind |
| The tool returns `passed` for the current overlay and `rejected` for `replicas: 5` | kind, called from Claude Code |
| A bad path, a missing kubeconfig and an unreachable server do not pass | Kubernetes API test server |
| 20 unit tests, no cluster needed | CI |

The 12 cases are in `precheck/acceptance.py` and are run by hand, not in CI.

## Limits

- `passed` is not a promise that the deployment will work. Each result lists
  what was not checked, such as total usage of all replicas, Argo CD project
  limits, and whether containers start.
- A rejection may name only the first broken rule. Fix it and check again.
- The check reads the files in the working folder, not a commit. Uncommitted
  edits are included, so the result can differ from what is pushed.
- The rules are those installed in the cluster now. A change to the rules that
  has not been applied yet is not seen.
- Violation messages can contain text from manifests and reach the AI agent.
  The tool describes them as data, not instructions, which lowers the risk of
  prompt injection but does not remove it.
- This runs on a local kind cluster with one maintainer. So far the check has
  rejected only deliberate test cases.
