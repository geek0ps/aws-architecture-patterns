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

## Approaches compared

Two networking decisions come up on every cluster: how traffic gets to your pods, and where pod IP addresses come from.

### Exposing services

Kubernetes Services and Ingresses become AWS load balancers or VPC Lattice services. Pick by protocol and by who the callers are.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. ALB Ingress with the Load Balancer Controller](#option-a-alb-ingress-with-the-load-balancer-controller) | You serve HTTP or gRPC and want host or path routing, TLS, WAF and login at the load balancer. | One ALB per Ingress gets expensive; use IngressGroups to share. |
| [B. NLB for TCP, UDP and PrivateLink](#option-b-nlb-for-tcp-udp-and-privatelink) | Traffic is not HTTP, clients need fixed IPs to allow-list, or you offer a service to other accounts privately. | No path routing, WAF or OIDC; terminate TLS in the pod or on the NLB. |
| [C. VPC Lattice with the Gateway API Controller](#option-c-vpc-lattice-with-the-gateway-api-controller) | Callers are in other clusters, VPCs or accounts, CIDRs overlap, or callers include Lambda and EC2. | Lattice charges per service-hour, per GB and per request. For a few services inside one VPC, plain Kubernetes Services are cheaper. |

#### Option A: ALB Ingress with the Load Balancer Controller

![An Ingress becomes an internet-facing ALB with host and path rules, WAF and an ACM certificate, routing straight to pod IPs](diagrams/pattern-alb-ingress.drawio.svg)

**How it works.** The AWS Load Balancer Controller (built into Auto Mode) turns Ingress resources into an ALB with listener rules and IP target groups. IngressGroups let many Ingresses share one ALB. WAF, ACM certificates and OIDC login are set with annotations.

**Choose it when.** You serve HTTP or gRPC and want host or path routing, TLS, WAF and login at the load balancer.

**Watch out for**

- One ALB per Ingress gets expensive; use IngressGroups to share.
- Use readiness gates so rollouts wait until new pods are healthy in the target group.

#### Option B: NLB for TCP, UDP and PrivateLink

![A Service of type LoadBalancer becomes a public NLB with an Elastic IP per AZ, and an internal NLB behind an endpoint service shares it with a partner account](diagrams/pattern-nlb-service.drawio.svg)

**How it works.** A Service of type LoadBalancer with the controller's annotations becomes an NLB with pod IP targets. It passes TCP and UDP, keeps the client IP and can have fixed Elastic IPs. An internal NLB behind a VPC endpoint service lets other accounts reach the Service over PrivateLink.

**Choose it when.** Traffic is not HTTP, clients need fixed IPs to allow-list, or you offer a service to other accounts privately.

**Watch out for**

- No path routing, WAF or OIDC; terminate TLS in the pod or on the NLB.
- PrivateLink charges per endpoint-hour and per GB on the consumer side.

#### Option C: VPC Lattice with the Gateway API Controller

![Clusters in three accounts publish services to a shared VPC Lattice service network and call each other by name with IAM auth policies](diagrams/pattern-vpc-lattice.drawio.svg)

**How it works.** A VPC Lattice service network, shared from a network account with AWS RAM. Each cluster runs the AWS Gateway API Controller, so an HTTPRoute becomes a Lattice service. Callers use a DNS name, Lattice routes to pods, Lambda functions or EC2 instances, and IAM auth policies decide who may call what.

**Choose it when.** Callers are in other clusters, VPCs or accounts, CIDRs overlap, or callers include Lambda and EC2.

**Watch out for**

- Lattice charges per service-hour, per GB and per request. For a few services inside one VPC, plain Kubernetes Services are cheaper.
- Lattice handles HTTP, HTTPS, gRPC and TCP; it is not a general network path for everything.

**Go deeper.** [Canary releases through the VPC Lattice gateway](vpc-lattice-gateway/README.md) shows how to release through it step by step, with test results and the limits found.

### Pod IP addresses

By default every pod takes an IP from the node's subnet. When that runs out, you have three ways out.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Prefix delegation](#option-a-prefix-delegation) | Nodes hit their pod limit before running out of CPU or memory, and the subnets still have room. | Each prefix needs 16 contiguous free addresses; reserve them with a subnet CIDR reservation in busy subnets. |
| [B. Custom networking with a secondary CIDR](#option-b-custom-networking-with-a-secondary-cidr) | Subnets are full, the corporate IP plan cannot give you more, and you must stay on IPv4. | Each node fits fewer pods, because the primary ENI no longer holds pod IPs. |
| [C. IPv6 cluster](#option-c-ipv6-cluster) | You are building a new cluster and IP space is tight. It removes pod IP limits for good. | The IP family is fixed when the cluster is created; existing IPv4 clusters need a new cluster. |

#### Option A: Prefix delegation

![The VPC CNI asks EC2 for /28 prefixes on the node ENI, so an m5.large goes from 29 to the recommended 110 pods](diagrams/pattern-prefix-delegation.drawio.svg)

**How it works.** With ENABLE_PREFIX_DELEGATION, the VPC CNI assigns /28 prefixes (16 addresses each) to node ENIs instead of single IPs. Nodes fit many more pods, and pods still get normal VPC addresses.

**Choose it when.** Nodes hit their pod limit before running out of CPU or memory, and the subnets still have room.

**Watch out for**

- Each prefix needs 16 contiguous free addresses; reserve them with a subnet CIDR reservation in busy subnets.
- It uses addresses faster, so it does not help when the subnets themselves are full.

#### Option B: Custom networking with a secondary CIDR

![Nodes use a small routable subnet; pods get IPs from a 100.64.0.0/16 secondary CIDR through custom networking and are SNATed on the way out](diagrams/pattern-ip-exhaustion.drawio.svg)

**How it works.** Add a secondary CIDR from 100.64.0.0/10 to the VPC and turn on VPC CNI custom networking. An ENIConfig per AZ puts pod ENIs in the new subnets, while nodes, load balancers and endpoints stay in the small routable range. Traffic leaving the VPC is translated to the node IP, so the corporate network never sees the pod range, and every VPC can reuse it.

**Choose it when.** Subnets are full, the corporate IP plan cannot give you more, and you must stay on IPv4.

**Watch out for**

- Each node fits fewer pods, because the primary ENI no longer holds pod IPs.
- An IPv6 cluster removes the limit entirely and is the better choice for new clusters that can use it.

#### Option C: IPv6 cluster

![In a dual-stack VPC, pods get IPv6 addresses from a /80 per node, leave through an egress-only internet gateway, and reach IPv4 through the node's IPv4 address](diagrams/pattern-ipv6.drawio.svg)

**How it works.** An IPv6 cluster gives every pod a globally unique IPv6 address from a /80 prefix per node. A dual-stack ALB serves IPv4 and IPv6 clients; pods reach IPv4 destinations through the node's IPv4 address and a NAT gateway.

**Choose it when.** You are building a new cluster and IP space is tight. It removes pod IP limits for good.

**Watch out for**

- The IP family is fixed when the cluster is created; existing IPv4 clusters need a new cluster.
- Check every add-on and tool for IPv6 support before you commit.
## Checklist

- [ ] Prefix delegation on; IP budget planned per AZ
- [ ] Secondary CIDR for pods if routable space is short
- [ ] Subnets tagged for the load balancer controller
- [ ] ALBs with target type `ip`, shared through IngressGroups, behind AWS WAF
- [ ] API endpoint private, public access off or limited to known CIDRs
- [ ] VPC endpoints for ECR, S3 and STS at minimum
- [ ] A mesh only where you need mTLS or traffic control the platform doesn't give you
