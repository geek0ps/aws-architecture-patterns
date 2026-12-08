# EKS networking

EKS networking is VPC networking. Pods get real VPC IP addresses, load balancers are real AWS load balancers, and the cluster API endpoint can be public, private or both. This guide covers:

1. The VPC CNI and how pods get IPs
2. Subnets and IP planning
3. Ingress: getting traffic into the cluster
4. Service-to-service traffic and service mesh
5. Private clusters and VPC endpoints

![EKS networking: an internet-facing ALB in public subnets sends traffic straight to pod IPs; nodes sit in private subnets and pods in a secondary 100.64.0.0/16 CIDR; the EKS control plane is reached through ENIs in the VPC; VPC endpoints serve ECR, S3 and STS; NAT gateways handle other egress](diagrams/eks-networking.drawio.svg)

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

| Option | Layer | Created from | Use it for |
|--------|-------|--------------|------------|
| **ALB** | 7 (HTTP/HTTPS, gRPC) | `Ingress` or Gateway API `HTTPRoute` | Web apps and APIs. Path and host routing, ACM certificates, AWS WAF, Cognito/OIDC auth |
| **NLB** | 4 (TCP/UDP/TLS) | `Service` of type `LoadBalancer` | Non-HTTP protocols, static IPs per AZ, very high connection counts, PrivateLink endpoint services |
| **In-cluster ingress controller** (NGINX, Envoy Gateway, Traefik) behind an NLB | 7, inside the cluster | Its own CRDs | Features the ALB lacks, or the same setup across clouds |

Key settings:

- **Target type `ip`** sends traffic from the load balancer straight to pod IPs. It skips the extra hop through a NodePort, and it is required for Fargate pods. Prefer it over `instance`.
- **IngressGroup** (`alb.ingress.kubernetes.io/group.name`) lets many Ingress objects share one ALB, so you don't pay for one ALB per service.
- **Readiness gates** stop rolling updates from removing old pods before the ALB has registered the new ones.
- Gateway API is the successor to `Ingress`. Gateway API support in the AWS Load Balancer Controller is generally available for ALB (`HTTPRoute`, `GRPCRoute`) and NLB (`TCPRoute`, `UDPRoute`). The AWS Gateway API Controller maps it to Amazon VPC Lattice instead.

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

## Patterns: real problems and how this solves them

### Stop running out of pod IP addresses

**Problem.** Every pod takes a VPC IP. The VPC got a /22 from the corporate IP plan, the subnets are full, and new pods are stuck in ContainerCreating.

**Solution.** Add a secondary CIDR from 100.64.0.0/10 to the VPC and turn on VPC CNI custom networking. An ENIConfig per AZ puts pod ENIs in the new subnets, while nodes, load balancers and endpoints stay in the small routable range. Traffic leaving the VPC is translated to the node IP, so the corporate network never sees the pod range, and every VPC can reuse it.

![Nodes use a small routable subnet; pods get IPs from a 100.64.0.0/16 secondary CIDR through custom networking and are SNATed on the way out](diagrams/pattern-ip-exhaustion.drawio.svg)

**Watch out for**

- Each node fits fewer pods, because the primary ENI no longer holds pod IPs.
- An IPv6 cluster removes the limit entirely and is the better choice for new clusters that can use it.

### Connect services across clusters and accounts

**Problem.** Services in different clusters, VPCs and accounts need to call each other. The VPC CIDRs overlap, and peering every pair of VPCs does not scale.

**Solution.** A VPC Lattice service network, shared from a network account with AWS RAM. Each cluster runs the AWS Gateway API Controller, so an HTTPRoute becomes a Lattice service. Callers use a DNS name, Lattice routes to pods, Lambda functions or EC2 instances, and IAM auth policies decide who may call what.

![Clusters in three accounts publish services to a shared VPC Lattice service network and call each other by name with IAM auth policies](diagrams/pattern-vpc-lattice.drawio.svg)

**Watch out for**

- Lattice charges per service-hour, per GB and per request. For a few services inside one VPC, plain Kubernetes Services are cheaper.
- Lattice handles HTTP, HTTPS, gRPC and TCP; it is not a general network path for everything.
## Checklist

- [ ] Prefix delegation on; IP budget planned per AZ
- [ ] Secondary CIDR for pods if routable space is short
- [ ] Subnets tagged for the load balancer controller
- [ ] ALBs with target type `ip`, shared through IngressGroups, behind AWS WAF
- [ ] API endpoint private, public access off or limited to known CIDRs
- [ ] VPC endpoints for ECR, S3 and STS at minimum
- [ ] A mesh only where you need mTLS or traffic control the platform doesn't give you
