# Security boundaries

<!-- markdownlint-disable MD013 -->

| Risk | Control | What it does not cover |
| --- | --- | --- |
| A broken Deployment is shipped | Admission policy in `Deny` | Only Deployments in namespace `dev` |
| A privileged container runs | Restricted Pod Security Admission | - |
| Argo CD applies unexpected resources | One AppProject per part, `default` locked | The Argo CD controller itself is cluster-wide |
| One service uses up the cluster | ResourceQuota and LimitRange | No ephemeral-storage limit |
| A build input changes silently | Pinned digests, SHAs, and checksums | No image signing, SBOM, or vulnerability scan |

A cluster administrator can change or remove all of these. There is no
NetworkPolicy. This runs on a local kind cluster and is not production-ready.
The repositories have one maintainer, so there is no independent review.
