# Security boundaries

<!-- markdownlint-disable MD013 -->

| Risk | Control | What it does not cover |
| --- | --- | --- |
| A broken Deployment is shipped | Admission policy in `Deny` | Only Deployments in namespace `dev` |
| A privileged container runs | Restricted Pod Security Admission | - |
| Argo CD applies unexpected resources | One AppProject per part, `default` locked | The Argo CD controller itself is cluster-wide |
| One service uses up the cluster | ResourceQuota and LimitRange | No ephemeral-storage limit |
| The pre-deploy check changes the cluster | Own account that may only send dry runs; one-hour token | The administrator kubeconfig on the same computer |
| A build input changes silently | Pinned digests, SHAs, and checksums | No image signing, SBOM, or vulnerability scan |

The dry-run-only rule is installed by `make bootstrap`, not by Argo CD, so it is
not restored automatically. `make precheck-kubeconfig` refuses to issue a token
while it is missing.

A cluster administrator can change or remove all of these. There is no
NetworkPolicy. This runs on a local kind cluster and is not production-ready.
The repositories have one maintainer, so there is no independent review.
