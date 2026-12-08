# EKS networking

EKS networking is VPC networking. Pods get real VPC IP addresses, load balancers are real AWS load balancers, and the cluster API endpoint can be public, private or both. This guide covers:

1. The VPC CNI and how pods get IPs
2. Subnets and IP planning
3. Ingress: getting traffic into the cluster
4. Service-to-service traffic and service mesh
5. Private clusters and VPC endpoints

![EKS VPC layout over three AZs: public subnets with the ALB and NAT gateways; private node subnets; a secondary 100.64.0.0/16 CIDR for pod subnets; VPC endpoints for ECR, S3, STS and CloudWatch Logs; and the EKS control plane reached through cross-account ENIs in the node subnets](diagrams/vpc-layout.svg)

*A VPC that won't run out of IPs: routable node and load balancer subnets, plus a secondary CIDR just for pods.*

## 1. The Amazon VPC CNI

The default CNI plugin gives each pod an IP address from the VPC. Pods talk to other VPC resources (RDS, other VPCs over Transit Gateway, on-premises) with no overlay and no NAT.

How it works: the `aws-node` DaemonSet attaches extra ENIs to each node and keeps a warm pool of secondary IPs on them. Each new pod takes one.

The catch: each instance type has a limit on ENIs and IPs per ENI, which caps both pods per node and how fast you use up subnet space.

| Mode | What it does | Use it when |
|------|-------------|-------------|
| **Secondary IPs (default)** | One VPC IP per pod from the node's ENIs | Small clusters, plenty of IP space |
| **Prefix delegation** | Assigns /28 prefixes (16 IPs) to ENIs instead of single IPs | Almost always on Nitro instances. Raises pods per node (up to 110 on most sizes) and speeds up pod start. Needs contiguous free /28 blocks, so avoid fragmented subnets. |
| **Custom networking** | Pods use subnets from a different CIDR than nodes, set per AZ with `ENIConfig` | Routable IP space is scarce. Put pods in a secondary CIDR such as `100.64.0.0/16`. |
| **Security groups for pods** | Gives selected pods their own branch ENI and security groups | A pod must be allowed into an RDS or ElastiCache security group on its own, not as "any pod on this node" |
| **IPv6** | Pods get IPv6 addresses from the node's /80 prefix | You want to remove IP exhaustion for good. Cluster must be created as IPv6; egress to IPv4-only services goes through NAT64 or the node's IPv4 address. |

Alternatives such as Cilium or Calico (in overlay mode) work too, but you lose native VPC routing to pods and take on support of the CNI yourself. Cilium can also run alongside the VPC CNI in chaining mode for its network policy and observability features.

## 2. Subnets and IP planning

Plan for pod IPs, not node IPs. A 50-node cluster running 30 pods per node needs 1,500+ pod IPs, plus warm-pool spare.

| Subnet tier | Size per AZ | Holds |
|-------------|-------------|-------|
| Public | /24 | Internet-facing ALBs and NLBs, NAT gateways |
| Private (nodes) | /22 to /20 | Nodes, internal load balancers, control plane ENIs |
| Pod (secondary CIDR) | /18 or larger from `100.64.0.0/10` | Pods only, with custom networking |

Rules that save pain later:

- **Tag subnets** so the AWS Load Balancer Controller finds them: `kubernetes.io/role/elb = 1` on public, `kubernetes.io/role/internal-elb = 1` on private.
- **The cluster subnets you choose at creation** host the control plane ENIs. Give them a few free IPs and keep them small (/28 is enough). You can change them later, but they must stay in the same VPC.
- **Use a secondary CIDR from 100.64.0.0/10** (carrier-grade NAT space) for pods when the corporate network has no large free block. It is not routed outside the VPC, so pods reach on-premises through the node's IP or a private NAT gateway.
- **Don't share pod subnets with other workloads.** Prefix delegation needs contiguous /28 blocks.
- **Leave room.** Over-sizing a /16 secondary CIDR costs nothing. Running out means rebuilding.

## 3. Ingress

The AWS Load Balancer Controller watches Kubernetes objects and creates AWS load balancers. EKS Auto Mode includes it.

![Traffic into EKS: Route 53 to an internet-facing ALB with AWS WAF and an ACM certificate; ALB target type ip sends traffic straight to pod IPs; an NLB handles TCP/UDP; inside the cluster, services talk through kube-proxy, a mesh, or VPC Lattice](diagrams/ingress-paths.svg)

| Option | Layer | Created from | Use it for |
|--------|-------|--------------|------------|
| **ALB** | 7 (HTTP/HTTPS, gRPC) | `Ingress` or Gateway API `HTTPRoute` | Web apps and APIs. Path and host routing, ACM certificates, AWS WAF, Cognito/OIDC auth |
| **NLB** | 4 (TCP/UDP/TLS) | `Service` of type `LoadBalancer` | Non-HTTP protocols, static IPs per AZ, very high connection counts, PrivateLink endpoint services |
| **In-cluster ingress controller** (NGINX, Envoy Gateway, Traefik) behind an NLB | 7, inside the cluster | Its own CRDs | Features the ALB lacks, or the same setup across clouds |

Key settings:

- **Target type `ip`** sends traffic from the load balancer straight to pod IPs. It skips the extra hop through a NodePort, and it is required for Fargate pods. Prefer it over `instance`.
- **IngressGroup** (`alb.ingress.kubernetes.io/group.name`) lets many Ingress objects share one ALB, so you don't pay for one ALB per service.
- **Readiness gates** stop rolling updates from removing old pods before the ALB has registered the new ones.
- Gateway API is the successor to `Ingress`. The AWS Load Balancer Controller supports it for ALB and NLB, and the AWS Gateway API Controller maps it to Amazon VPC Lattice.

## 4. Service-to-service traffic and service mesh

By default, pods reach each other through `ClusterIP` Services and kube-proxy. That is enough for most clusters. Add a mesh only for a specific need.

| Option | What you get | Cost |
|--------|-------------|------|
| **Plain Services** | Load balancing and DNS | Nothing extra |
| **Amazon VPC Lattice** | Service-to-service networking across clusters, VPCs and accounts, with IAM auth policies. No sidecars | Per-service-hour and per-GB charges |
| **Istio** (sidecar or ambient mode) | mTLS, retries, traffic splitting, rich telemetry | Extra components to run and upgrade. Ambient mode avoids per-pod sidecars |
| **Linkerd** | mTLS and golden metrics with a small footprint | Fewer features than Istio |
| **Cilium service mesh** | mTLS and L7 policy using eBPF, if Cilium is your CNI | Ties the mesh to the CNI choice |

AWS App Mesh reached end of support on 30 September 2026. Move App Mesh users to VPC Lattice or Istio.

## 5. Private clusters and endpoints

The Kubernetes API endpoint has two switches:

| Setting | Public access | Private access | Effect |
|---------|--------------|----------------|--------|
| Default | On | Off | API reachable from the internet. Nodes also use the public endpoint. |
| **Recommended** | On, limited to your CIDRs | On | Nodes and in-VPC tools use the private endpoint. Admins reach it from known IPs. |
| **Fully private** | Off | On | API only reachable from the VPC or connected networks (VPN, Direct Connect, Transit Gateway). |

A fully private cluster with no NAT gateway needs VPC endpoints for everything nodes and add-ons call:

- Gateway endpoint: `s3` (ECR image layers come from S3)
- Interface endpoints: `ecr.api`, `ecr.dkr`, `sts`, `ec2`, `logs`, `elasticloadbalancing`, `eks`, `eks-auth` (Pod Identity), plus any service your workloads call (`secretsmanager`, `ssm`, `kms`, `sqs`, and so on)

Interface endpoints bill per AZ per hour. Share them from a central networking VPC through Route 53 Resolver and Transit Gateway when you have many clusters.

## Checklist

- [ ] Prefix delegation on; IP budget planned per AZ
- [ ] Secondary CIDR for pods if routable space is short
- [ ] Subnets tagged for the load balancer controller
- [ ] ALBs with target type `ip`, shared through IngressGroups, behind AWS WAF
- [ ] API endpoint private, public access off or limited to known CIDRs
- [ ] VPC endpoints for ECR, S3 and STS at minimum
- [ ] A mesh only where you need mTLS or traffic control the platform doesn't give you
