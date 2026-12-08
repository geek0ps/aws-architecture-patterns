# EKS deployment architectures

Three decisions shape an EKS platform:

1. How many clusters, and what each one is for.
2. How you spread across Availability Zones and Regions.
3. What runs your pods: managed node groups, Karpenter, Fargate or EKS Auto Mode.

![Multi-Region EKS: Route 53 sends users to an ALB in each Region; each Region runs one cluster over three AZs with Karpenter nodes; Aurora Global Database replicates data; the EKS Argo CD capability syncs both clusters from Git](diagrams/eks-multi-region.drawio.svg)

*Two Regions, one cluster each, every cluster spread over three AZs. Route 53 picks the Region; the ALB and the scheduler spread load across AZs.*

## 1. Single cluster or many

| Pattern | What it looks like | Good for | Watch out for |
|---------|-------------------|----------|---------------|
| **One shared cluster** | All teams and environments share one cluster, split by namespace | Small teams, low cost, one thing to upgrade | One bad change or upgrade affects everyone. Namespaces are a weak boundary for untrusted tenants. |
| **Cluster per environment** | `dev`, `staging`, `prod` clusters, often in separate AWS accounts | Most organisations. Clear blast radius, upgrades tested in dev first | More clusters to upgrade and keep in sync. Use GitOps (Argo CD or Flux) so they don't drift. The EKS Argo CD capability runs Argo CD for you. |
| **Cluster per team or tenant** | Each team or customer gets its own cluster | Hard isolation, compliance, per-tenant billing | Control plane cost per cluster, many upgrades, shared tooling needs a fleet approach. |
| **Cells** | Many identical clusters, each serving a slice of users | Very large scale, limiting blast radius to one cell | Needs a routing layer and automation that treats clusters as cattle. |

Put clusters in separate AWS accounts when they belong to different environments or teams. The account is the strongest boundary AWS gives you for IAM, quotas and billing.

## 2. Availability Zones and Regions

### Multi-AZ (do this always)

The control plane already runs in three AZs. Your data plane should too.

- Give the cluster subnets in at least three AZs.
- Use `topologySpreadConstraints` with `topology.kubernetes.io/zone` so replicas land in different AZs. Add a `PodDisruptionBudget` so node drains and upgrades don't take all replicas at once.
- EBS volumes live in one AZ. A pod with an EBS volume can only run in that AZ. For managed node groups, create one node group per AZ so the Cluster Autoscaler can add a node in the right AZ. Karpenter and Auto Mode handle this for you.
- Cross-AZ traffic costs money ($0.01/GB each way). Topology-aware routing (`service.kubernetes.io/topology-mode: Auto`) keeps Service traffic in the same AZ where it can.
- NAT gateways should be one per AZ, so losing an AZ doesn't cut egress for the others.

### Multi-region

Go multi-region for disaster recovery, data residency, or latency to users in other parts of the world. It is not needed for AZ failures.

| Model | How it works | Recovery time | Cost and effort |
|-------|--------------|---------------|-----------------|
| **Backup and restore** | Back up manifests (Git) and volumes (AWS Backup or Velero). Rebuild in a second Region when needed. | Hours | Lowest |
| **Pilot light / warm standby** | A smaller cluster runs in the second Region with the same GitOps config. Data is replicated. Scale up on failover. | Minutes | Medium |
| **Active-active** | Full clusters in both Regions take traffic through Route 53 latency or failover routing, or AWS Global Accelerator. | Seconds to minutes | Highest. Data layer must handle writes in two Regions (DynamoDB global tables, Aurora Global Database). |

The hard part of multi-region is data, not Kubernetes. Stateless services fail over easily. Databases and queues need their own replication design.

## 3. Compute options

| | Managed node groups | Karpenter | Fargate | EKS Auto Mode |
|---|---|---|---|---|
| **Who manages nodes** | You pick instance types; AWS manages the Auto Scaling group and node upgrades | You install Karpenter; it picks instances per pod | AWS. No nodes visible | AWS runs nodes, Karpenter, VPC CNI, CoreDNS, EBS and load balancer controllers |
| **Scaling** | Cluster Autoscaler, scales one node group at a time | Launches the best-fit instance in seconds, consolidates under-used nodes | Per pod | Built in, Karpenter-based |
| **Instance choice** | Fixed list per group | Any type that matches the NodePool rules, incl. Spot and Graviton | Sized from pod requests (up to 16 vCPU, 120 GB) | NodePools, like Karpenter |
| **DaemonSets** | Yes | Yes | No. Use sidecars | Yes |
| **GPUs, privileged pods, EBS** | Yes | Yes | No GPUs, no privileged pods, no EBS (EFS only) | Yes |
| **Upgrade effort** | Rolling update per group | Drift detection replaces old nodes | None | Nodes replaced automatically (14 days by default, up to 21) |
| **Cost** | EC2 price | EC2 price, usually lower through better bin-packing and Spot | Per-pod vCPU/GB price, higher per unit | EC2 price plus a management fee |

### How to choose

- **New cluster, small platform team:** EKS Auto Mode. You give up some control over AMIs and add-on versions in exchange for far less to run.
- **You want control and low cost:** Karpenter on EC2. Run Karpenter itself on a small managed node group or on Fargate.
- **Steady, predictable workloads or strict instance standards:** managed node groups.
- **Spiky batch jobs or isolated tenants without node access:** Fargate for those namespaces, alongside one of the above.

A common production mix: a small managed node group (two or three nodes across AZs) for system add-ons and Karpenter itself, Karpenter NodePools for everything else, and Fargate profiles for one or two namespaces that need per-pod isolation.

## Approaches compared

Two decisions shape how workloads run on EKS: what compute the pods run on, and how new versions get to the cluster.

### Compute: what runs your pods

You can run pods on node groups you manage, on nodes AWS manages for you, or on no nodes at all. You can mix them in one cluster.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Managed node groups with Cluster Autoscaler](#option-a-managed-node-groups-with-cluster-autoscaler) | You want fixed, predictable node shapes, already run node groups, or need a feature Karpenter and Auto Mode do not have yet. | Scaling takes minutes and is limited to the shapes you defined; many workload types mean many node groups. |
| [B. EKS Auto Mode](#option-b-eks-auto-mode) | You want Karpenter-style scaling and patched nodes without running the controllers yourself. | There is a management fee per Auto Mode node on top of EC2. |
| [C. Fargate profiles](#option-c-fargate-profiles) | You run a few small or bursty workloads and want zero node operations, or strong isolation between pods. | No DaemonSets, GPUs, EBS volumes, privileged pods or Pod Identity; use sidecars, EFS and IRSA instead. |
| [D. Karpenter with Spot and On-Demand pools](#option-d-karpenter-with-spot-and-on-demand-pools) | Most of your bill is compute, workloads tolerate interruption, and you run Karpenter yourself or through Auto Mode. | Pods on Spot must tolerate being stopped with two minutes' notice. Use PodDisruptionBudgets and keep stateful and system pods on On-Demand. |

#### Option A: Managed node groups with Cluster Autoscaler

![Cluster Autoscaler raises the desired count of the managed node group whose instance shape fits a pending pod; EKS replaces nodes on updates](diagrams/pattern-node-groups.drawio.svg)

**How it works.** Each managed node group is an Auto Scaling group with one instance shape. Cluster Autoscaler watches for pending pods, works out which group's shape fits, and raises that group's desired count. EKS drains and replaces nodes when you update the AMI or Kubernetes version.

**Choose it when.** You want fixed, predictable node shapes, already run node groups, or need a feature Karpenter and Auto Mode do not have yet.

**Watch out for**

- Scaling takes minutes and is limited to the shapes you defined; many workload types mean many node groups.
- Keep one instance shape per group, or the autoscaler's predictions go wrong.

#### Option B: EKS Auto Mode

![EKS Auto Mode turns pending pods, NodePools, Ingresses and PVCs into managed EC2 nodes, ALBs and EBS volumes that AWS runs in your account](diagrams/pattern-auto-mode.drawio.svg)

**How it works.** AWS runs Karpenter, the load balancer controller, the EBS CSI driver, the VPC CNI and CoreDNS outside your cluster. You apply workloads and NodePools; Auto Mode launches Bottlerocket nodes, creates load balancers and volumes, and replaces nodes for patching at least every 21 days.

**Choose it when.** You want Karpenter-style scaling and patched nodes without running the controllers yourself.

**Watch out for**

- There is a management fee per Auto Mode node on top of EC2.
- No SSH or SSM on nodes, and a read-only root file system; tools that need host access will not work.

#### Option C: Fargate profiles

![Pods that match a Fargate profile run in their own micro VM with their own ENI, logging through the built-in Fluent Bit and storing shared files on EFS](diagrams/pattern-fargate.drawio.svg)

**How it works.** A Fargate profile selects pods by namespace and labels. Each matching pod runs in its own micro VM with its own kernel and ENI, billed for the CPU and memory it requests. There are no nodes to patch or scale.

**Choose it when.** You run a few small or bursty workloads and want zero node operations, or strong isolation between pods.

**Watch out for**

- No DaemonSets, GPUs, EBS volumes, privileged pods or Pod Identity; use sidecars, EFS and IRSA instead.
- Per-pod pricing costs more than well-packed nodes for steady workloads.

#### Option D: Karpenter with Spot and On-Demand pools

![Karpenter launches diversified Spot nodes, falls back to On-Demand, and drains nodes on a Spot interruption notice from EventBridge and SQS](diagrams/pattern-spot-cost.drawio.svg)

**How it works.** Two Karpenter NodePools: a high-weight Spot pool that allows many instance families, sizes and AZs, and a low-weight On-Demand pool as fallback. Karpenter bin-packs pods, consolidates idle nodes, and drains a Spot node when EC2 sends the two-minute interruption notice. EKS Auto Mode runs Karpenter for you and handles interruptions; self-managed Karpenter needs the EventBridge rule and SQS queue.

**Choose it when.** Most of your bill is compute, workloads tolerate interruption, and you run Karpenter yourself or through Auto Mode.

**Watch out for**

- Pods on Spot must tolerate being stopped with two minutes' notice. Use PodDisruptionBudgets and keep stateful and system pods on On-Demand.
- The more instance types a NodePool allows, the less often Spot capacity runs out.

### Delivery: how releases reach the cluster

A pipeline can push changes into the cluster, or the cluster can pull them from Git. Either way, you can add progressive delivery on top.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Push from a pipeline](#option-a-push-from-a-pipeline) | You have a few clusters, already run pipelines, and want deploys to happen in order with tests between environments. | The pipeline holds credentials that can change the cluster, and needs network access to a private API endpoint. |
| [B. GitOps with Argo CD](#option-b-gitops-with-argo-cd) | You run many clusters or accounts and want Git to be the single record of what is deployed, with drift corrected automatically. | The hub becomes critical: if it is down, nothing deploys (running workloads are unaffected). |
| [C. Canary releases with Argo Rollouts](#option-c-canary-releases-with-argo-rollouts) | A bad release must reach only a few users and roll back without anyone watching. It works with either push or GitOps delivery. | Your metrics must be good enough to judge a canary on a small slice of traffic. |

#### Option A: Push from a pipeline

![CodePipeline and CodeBuild build and push an image to ECR, then a deploy job with an access entry runs helm upgrade against the cluster](diagrams/pattern-push-pipeline.drawio.svg)

**How it works.** CI builds and tests the image, pushes it to ECR, then a deploy job runs helm upgrade (or kubectl apply) against the cluster. The job's IAM role is mapped to Kubernetes permissions with an access entry, often limited to one namespace.

**Choose it when.** You have a few clusters, already run pipelines, and want deploys to happen in order with tests between environments.

**Watch out for**

- The pipeline holds credentials that can change the cluster, and needs network access to a private API endpoint.
- Drift is invisible: a manual kubectl change stays until the next deploy overwrites it.

#### Option B: GitOps with Argo CD

![A hub cluster with managed Argo CD syncs dev and production clusters from Git, and ACK creates their AWS resources](diagrams/pattern-gitops-fleet.drawio.svg)

**How it works.** A hub cluster in a platform account runs the managed Argo CD and ACK EKS Capabilities. Argo CD syncs every workload cluster from Git, using ApplicationSets so one entry adds a cluster. ACK creates the AWS resources (RDS, SQS, Aurora) from Kubernetes manifests in the target accounts. A change reaches dev first, and the same commit is promoted to production.

**Choose it when.** You run many clusters or accounts and want Git to be the single record of what is deployed, with drift corrected automatically.

**Watch out for**

- The hub becomes critical: if it is down, nothing deploys (running workloads are unaffected).
- Keep secrets out of Git. Reference them from Secrets Manager instead.

#### Option C: Canary releases with Argo Rollouts

![Argo Rollouts shifts ALB traffic from stable to canary pods in steps and checks CloudWatch metrics before each step](diagrams/pattern-canary-rollouts.drawio.svg)

**How it works.** A Rollout replaces the Deployment and lists canary steps. Through the AWS Load Balancer Controller it sets ALB target group weights, runs an analysis against CloudWatch or Prometheus at each step, and promotes or rolls back on its own.

**Choose it when.** A bad release must reach only a few users and roll back without anyone watching. It works with either push or GitOps delivery.

**Watch out for**

- Your metrics must be good enough to judge a canary on a small slice of traffic.
- Two versions run at once, so database changes must stay backward compatible.
## Checklist

- [ ] Clusters split by environment, in separate AWS accounts
- [ ] Subnets and nodes in at least three AZs; one NAT gateway per AZ
- [ ] Topology spread constraints and PodDisruptionBudgets on every critical Deployment
- [ ] Cluster config and workloads in Git, applied by GitOps
- [ ] A tested recovery plan, with data replication sized to your recovery time objective
- [ ] Upgrade cadence that keeps every cluster on standard support

## Managed platform add-ons

EKS Capabilities run common platform tools inside AWS instead of in your cluster:

| Capability | What it does |
|------------|-------------|
| **Argo CD** | GitOps: syncs manifests from Git to one or many clusters |
| **AWS Controllers for Kubernetes (ACK)** | Creates AWS resources (S3 buckets, RDS databases, SQS queues) from Kubernetes objects |
| **kro** | Groups related Kubernetes and ACK resources into one reusable API |

AWS patches and scales them, so they don't use node capacity or need upgrades from you.

## Upgrades

Each Kubernetes version gets about 14 months of standard support ($0.10 per cluster-hour) and 12 more months of extended support ($0.60 per cluster-hour). If a control plane upgrade causes problems, EKS can roll the cluster back to the previous version within 7 days. Test upgrades in a lower environment first anyway: add-ons and workloads don't roll back with the control plane.
