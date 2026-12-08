# Amazon EKS

Amazon Elastic Kubernetes Service (EKS) runs the Kubernetes control plane for you across three Availability Zones. You decide where pods run, how they reach the network, where their data lives and who can do what. These four guides cover those decisions.

| Topic | What it covers |
|-------|----------------|
| [Deployment architectures](deployment-architectures/README.md) | Single vs multi-cluster, multi-AZ, multi-region, compute (managed node groups, Karpenter, Fargate, Auto Mode), EKS Capabilities and upgrades |
| [Networking](networking/README.md) | VPC CNI, subnets and IP planning, ingress with the AWS Load Balancer Controller, service mesh, private API endpoints |
| [Storage](storage/README.md) | EBS CSI, EFS CSI, FSx, Mountpoint for Amazon S3, S3 Files, and when to use each |
| [Security](security/README.md) | IRSA and Pod Identity, access entries, network policies, secrets, image scanning, guardrails |

## The shared responsibility split

| AWS runs | You run |
|----------|---------|
| API servers, etcd, scheduler and controller manager, across three AZs | Worker nodes, unless you use Fargate or Auto Mode |
| Control plane patching and scaling | Kubernetes version upgrades (you trigger them) |
| etcd encryption and backups | Add-ons: VPC CNI, CoreDNS, kube-proxy, CSI drivers |
| | Workloads, RBAC, network policies, IAM for pods |

With EKS Auto Mode, AWS also runs the nodes, the core add-ons, load balancer provisioning and block storage. You still own workloads, access and network policy.

## Cost basics

- Control plane: $0.10 per cluster-hour on standard support, $0.60 on extended support. Upgrade before a version leaves standard support (about 14 months after release) or the price goes up six times.
- Compute, load balancers, NAT gateways, storage and data transfer bill as usual on top.
- Auto Mode adds a management fee per instance on top of the EC2 price.
