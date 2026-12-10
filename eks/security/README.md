# EKS security

EKS security has two identity systems that meet at the cluster: AWS IAM and Kubernetes RBAC. Most mistakes happen where they join. This guide covers:

1. People and CI reaching the cluster: access entries
2. Pods reaching AWS: IRSA and EKS Pod Identity
3. Pods reaching each other: network policies
4. Secrets
5. Images: scanning and signing
6. Guardrails: admission policy, runtime detection, account controls

![EKS security layers: humans and CI authenticate with IAM and are mapped to Kubernetes permissions through access entries; pods get AWS credentials from Pod Identity or IRSA; network policies limit pod-to-pod traffic; secrets come from Secrets Manager through the CSI driver or External Secrets; images are scanned in ECR and checked by admission policies; GuardDuty watches runtime and audit logs](diagrams/eks-security.drawio.svg)

## 1. Access entries: who can use the cluster

Every call to the Kubernetes API is authenticated with IAM. Access entries map an IAM principal (a role or user) to Kubernetes permissions, through the EKS API rather than a ConfigMap inside the cluster.

- Set the cluster authentication mode to `API`. The old `aws-auth` ConfigMap is deprecated; one typo in it could lock everyone out.
- Give each entry either an **EKS access policy** (`AmazonEKSClusterAdminPolicy`, `AmazonEKSAdminPolicy`, `AmazonEKSEditPolicy`, `AmazonEKSViewPolicy`), scoped to the cluster or to namespaces, or **Kubernetes groups** that you bind with your own RBAC.
- Map **IAM roles**, not users. People come in through IAM Identity Center permission sets; CI uses its own role (GitHub Actions through OIDC, for example).
- Turn off `bootstrapClusterCreatorAdminPermissions` in production and grant admin explicitly, so the identity that ran Terraform doesn't keep hidden admin rights.
- Because access entries live in the EKS API, you can manage them with IAM-aware tools and audit them in CloudTrail.

## 2. IAM for pods: IRSA vs Pod Identity

Pods should never use the node's instance role for application access. Give each workload its own IAM role.

| | IRSA (IAM roles for service accounts) | EKS Pod Identity |
|---|---|---|
| **How it works** | Each cluster has an OIDC provider. A projected token is exchanged with STS through `AssumeRoleWithWebIdentity` | The Pod Identity Agent (a DaemonSet add-on) hands out credentials from the EKS Auth API |
| **Setup per cluster** | Create an IAM OIDC provider; trust policy names the cluster's OIDC URL | Install the add-on once; no OIDC provider |
| **Role trust policy** | Different for every cluster | One trust policy (`pods.eks.amazonaws.com`) reused across clusters |
| **Binding** | Annotation on the ServiceAccount | Pod Identity association, created through the EKS API |
| **Session tags** | No | Yes: cluster name, namespace, service account. Use them in ABAC policies |
| **Cross-account** | Trust the other account's OIDC provider | Built in: set `targetRoleArn` on the association and EKS chains into the other account's role |
| **Works on** | EC2, Fargate, self-managed Kubernetes on AWS | EC2 and Auto Mode nodes. Not Fargate |
| **Limits** | OIDC providers per account (100 by default), trust policy size, STS request quota | Associations per cluster. Does not use your account's STS quota |

Use Pod Identity for new work on EC2 nodes. Keep IRSA for Fargate pods and for tools that only support it.

For pods that call other clouds, SaaS APIs or each other without stored secrets, see [keyless workload identity](../../multi-cloud/keyless-workload-identity/README.md).

Other rules:

- **Block pods from the node's role.** Require IMDSv2 and set the hop limit to 1 on node launch templates, so pods in their own network namespace can't reach the instance metadata service.
- **Least privilege per workload.** One role per service account, scoped to the exact resources it needs.

## 3. Network policies

By default every pod can reach every other pod. Network policies change that.

- The VPC CNI enforces standard Kubernetes `NetworkPolicy` with eBPF. Turn it on with `enableNetworkPolicy: "true"` in the add-on config.
- With VPC CNI v1.21.1 or later on Kubernetes 1.29 or later, `ClusterNetworkPolicy` lets platform admins set cluster-wide rules that namespace owners can't override. DNS (FQDN) based egress rules work only on EKS Auto Mode nodes.
- Calico and Cilium are alternatives with extra features, such as L7 rules.
- Start with a **default-deny** policy in each namespace, then allow only the traffic each app needs, including DNS to CoreDNS.
- Network policies work inside the cluster. For traffic from pods to RDS or other VPC resources, use **security groups for pods** (see [networking](../networking/README.md)) so the database can allow just that workload.
- To control which internet domains each pod can reach, across many accounts and for ECS too, see [per-pod egress control](../../multi-account/egress-control/README.md).

## 4. Secrets

Kubernetes Secrets are base64-encoded, not encrypted, unless you add encryption.

| Option | How it works | Trade-off |
|--------|-------------|-----------|
| **Kubernetes Secrets with KMS envelope encryption** | EKS encrypts all Kubernetes API data in etcd by default (1.28 and later). Add your own KMS key for control over the key and its audit trail | Secret is still a plain Kubernetes object to anyone with RBAC read access |
| **Secrets Store CSI Driver + AWS provider (ASCP)** | Mounts secrets from Secrets Manager or Parameter Store as files at pod start, using the pod's IAM role | Secret never stored in etcd unless you turn on sync. Rotation needs the pod to re-read the file |
| **External Secrets Operator** | Copies secrets from Secrets Manager or Parameter Store into Kubernetes Secrets and keeps them in sync | Works with any app that reads env vars or Secrets. Secret does live in etcd |
| **AWS Workload Credentials Provider sidecar** (formerly Secrets Manager Agent) | A sidecar in each pod fetches secrets on request and caches them in memory; the app reads them from localhost | Secret never touches etcd or disk, and the newest value is served after rotation. The app must call the local endpoint |

Keep the source of truth in **AWS Secrets Manager** so rotation, auditing and cross-account sharing happen in one place. Restrict `get`, `list` and `watch` on Secrets in RBAC; `list` alone exposes every value.

See [Secrets: how values reach the pod](#secrets-how-values-reach-the-pod) below for a diagram of each option and when to choose it.

## 5. Images

- **Scan:** Turn on Amazon ECR enhanced scanning (Amazon Inspector). It scans on push and again when new CVEs are published, for OS packages and language libraries. Basic scanning only covers OS packages on push.
- **Pull only from your registries:** Use ECR pull-through cache rules for Docker Hub, Quay, GitHub and Kubernetes registries, and block other sources with an admission policy.
- **Sign and verify:** Sign images in CI with AWS Signer and Notation (or cosign), and verify signatures at admission with Kyverno or Ratify.
- **Immutable tags:** Set tag immutability on ECR repositories, and deploy by digest so what you scanned is what runs.
- **Minimal base images:** Distroless or Bottlerocket-style minimal images leave fewer packages to patch.

## 6. Guardrails

| Layer | Tool | What it stops |
|-------|------|---------------|
| **Admission** | Pod Security Admission (`restricted` level per namespace) | Privileged pods, host namespaces, running as root |
| **Admission** | Kyverno or OPA Gatekeeper | Anything you can write a rule for: required labels, allowed registries, no `latest` tags, resource limits |
| **Nodes** | Bottlerocket or EKS-optimised AMIs, IMDSv2, SSM instead of SSH | Drift and direct node access |
| **Runtime** | Amazon GuardDuty EKS Protection (audit logs) and Runtime Monitoring | Credential misuse, crypto mining, reverse shells, suspicious API calls |
| **Audit** | EKS control plane logs (`audit`, `authenticator`) to CloudWatch, CloudTrail for the EKS API | Gaps in who-did-what |
| **Account** | Service control policies, permission boundaries | Teams turning off logging, making the API endpoint public, or creating clusters outside approved Regions |
| **Posture** | AWS Security Hub with the CIS Amazon EKS benchmark | Misconfigured clusters across the organisation |

## Approaches compared

Two decisions decide how pods get AWS access and secrets. The supply chain pattern below protects what runs in the first place.

### Pod identity: how pods get AWS credentials

Never let pods use the node role. Give each service account its own IAM role with one of these.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. EKS Pod Identity](#option-a-eks-pod-identity) | Pods run on EC2 nodes (including Auto Mode). It is the default for new work. | Pod Identity does not work on Fargate pods; use IRSA there. |
| [B. IAM roles for service accounts (IRSA)](#option-b-iam-roles-for-service-accounts-irsa) | Pods run on Fargate, or a tool supports only IRSA. | Every new cluster needs an OIDC provider and changes to every role's trust policy. |

#### Option A: EKS Pod Identity

![Two pods with their own service accounts get credentials for separate least-privilege roles through the Pod Identity Agent and EKS Auth API](diagrams/pattern-pod-identity.drawio.svg)

**How it works.** EKS Pod Identity. Each app runs with its own service account, and an association maps it to its own IAM role. The Pod Identity Agent exchanges the pod's token for temporary credentials, session tags allow ABAC policies, and blocking the metadata service stops pods falling back to the node role.

**Choose it when.** Pods run on EC2 nodes (including Auto Mode). It is the default for new work.

**Watch out for**

- Pod Identity does not work on Fargate pods; use IRSA there.
- Associations are per cluster, so automate them with your cluster tooling.

#### Option B: IAM roles for service accounts (IRSA)

![A pod's projected token from the cluster OIDC issuer is exchanged at STS for credentials of a role that trusts only that service account](diagrams/pattern-irsa.drawio.svg)

**How it works.** Each cluster has an OIDC issuer and a matching IAM OIDC provider. The pod's service account token is exchanged with STS (AssumeRoleWithWebIdentity) for a role whose trust policy names the cluster and service account.

**Choose it when.** Pods run on Fargate, or a tool supports only IRSA.

**Watch out for**

- Every new cluster needs an OIDC provider and changes to every role's trust policy.
- OIDC providers per account are limited (100 by default).

### Secrets: how values reach the pod

All three keep the source of truth in Secrets Manager (or Parameter Store). They differ in where the value lands and how rotation reaches the app.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. External Secrets Operator](#option-a-external-secrets-operator) | Apps already read Kubernetes Secrets, you run GitOps, or pods run on Fargate. | The value lives in etcd: encrypt etcd with your KMS key and restrict get, list and watch on Secrets. |
| [B. Secrets Store CSI Driver with ASCP](#option-b-secrets-store-csi-driver-with-ascp) | You want secrets out of etcd, a platform team runs one add-on per cluster, and apps read files. | The pod does not start if retrieval fails. Rotation needs the alpha poll feature and an app that rereads files. |
| [C. Workload Credentials Provider sidecar](#option-c-workload-credentials-provider-sidecar) | Apps must get the newest value after rotation without a restart, must never write secrets to disk, or also run on ECS, Lambda or Fargate. | The app (or its entrypoint) must call the local endpoint, so it is a code change. |

#### Option A: External Secrets Operator

![External Secrets Operator reads Secrets Manager with its own IAM role and writes a Kubernetes Secret that the app pod mounts](diagrams/pattern-secrets-external-secrets.drawio.svg)

**How it works.** An ExternalSecret manifest (safe to keep in Git) names a Secrets Manager secret and a refresh interval. The operator reads it with its own IAM role and writes a normal Kubernetes Secret, which it keeps in sync after rotation.

**Choose it when.** Apps already read Kubernetes Secrets, you run GitOps, or pods run on Fargate.

**Watch out for**

- The value lives in etcd: encrypt etcd with your KMS key and restrict get, list and watch on Secrets.
- Pods do not see a new value in env vars until they restart; use a reloader or mount the Secret as a file.

#### Option B: Secrets Store CSI Driver with ASCP

![The CSI driver and ASCP mount secrets from Secrets Manager and Parameter Store as files when the pod starts, using the pod's own IAM role](diagrams/pattern-secrets-csi-driver.drawio.svg)

**How it works.** A SecretProviderClass lists what to mount. When the pod starts, the CSI driver and the AWS provider (ASCP, an EKS add-on) fetch the values with the pod's own role (Pod Identity or IRSA) and mount them as files on tmpfs.

**Choose it when.** You want secrets out of etcd, a platform team runs one add-on per cluster, and apps read files.

**Watch out for**

- The pod does not start if retrieval fails. Rotation needs the alpha poll feature and an app that rereads files.
- Not on Fargate, which cannot run the DaemonSet.

#### Option C: Workload Credentials Provider sidecar

![Each pod runs the AWCP sidecar, which fetches secrets on demand, caches them in memory, and can assume a role in a central secrets account](diagrams/pattern-secrets-sidecar.drawio.svg)

**How it works.** Each pod runs the AWS Workload Credentials Provider (AWCP, called Secrets Manager Agent until June 2026) as a sidecar. The app asks localhost for a secret; the sidecar fetches it, caches it in memory for a TTL, and can assume a different role per request.

**Choose it when.** Apps must get the newest value after rotation without a restart, must never write secrets to disk, or also run on ECS, Lambda or Fargate.

**Watch out for**

- The app (or its entrypoint) must call the local endpoint, so it is a code change.
- Each team owns the sidecar's image version and config; there is no cluster-wide add-on.

### More patterns: real problems and how to solve them

#### Run only images you built and scanned

![CodeBuild signs images with AWS Signer, ECR and Inspector store and scan them, an admission policy verifies signatures, and GuardDuty watches at runtime](diagrams/pattern-image-supply-chain.drawio.svg)

**Problem.** Anyone with deploy access can run any public image. A compromised base image or a typo in a tag would go straight to production.

**Solution.** CodeBuild builds the image and signs its digest with AWS Signer (Notation). ECR stores the image and signature, and Inspector scans it on push and when new CVEs appear. An admission policy (Kyverno, or Gatekeeper with the Notation plugin) rejects unsigned images and images from other registries, and GuardDuty Runtime Monitoring watches running containers.

**Watch out for**

- Run the admission policy in audit mode first, or it will block system images you forgot about.
- Signing proves where an image came from, not that it is safe; keep scanning.
## Checklist

- [ ] Authentication mode `API`; access entries for IAM roles only; no creator admin in production
- [ ] Pod Identity (or IRSA) for every workload that calls AWS; IMDSv2 with hop limit 1
- [ ] Default-deny network policies in every namespace
- [ ] Secrets in Secrets Manager, delivered by the CSI driver or External Secrets; KMS key for etcd encryption
- [ ] ECR enhanced scanning, immutable tags, signed images verified at admission
- [ ] Pod Security `restricted` by default; Kyverno or Gatekeeper for org rules
- [ ] GuardDuty EKS Protection and Runtime Monitoring on; audit logs shipped
