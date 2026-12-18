# AWS Architecture Patterns

Plain explanations of how to design workloads on AWS: the options each service gives you, the trade-offs between them, and diagrams of the common layouts.

Each service has its own folder. Inside it, each topic is a folder with a README and its diagrams. The guides explain choices; they are not step-by-step labs.

## Services

| Service | Topics |
|---------|--------|
| [Amazon EKS](eks/README.md) | [Deployment architectures](eks/deployment-architectures/README.md) · [Networking](eks/networking/README.md) · [Storage](eks/storage/README.md) · [Security](eks/security/README.md) |
| [Amazon ECS](ecs/README.md) | [Deployment architectures](ecs/deployment-architectures/README.md) · [Networking](ecs/networking/README.md) · [Storage](ecs/storage/README.md) · [Security](ecs/security/README.md) |
| [AWS Lambda](lambda/README.md) | [Deployment architectures](lambda/deployment-architectures/README.md) · [Networking](lambda/networking/README.md) · [Storage](lambda/storage/README.md) · [Security](lambda/security/README.md) |

## Cross-service patterns

Designs that cross accounts, clouds or services to solve one problem. They all live in [`patterns/`](patterns/README.md).

| Category | Pattern | The problem it solves |
|---|---|---|
| Security | [Per-pod egress control](patterns/egress-control/README.md) | A compromised package in one pod can send credentials anywhere on the internet |
| Security | [Keyless workload identity](patterns/keyless-workload-identity/README.md) | API keys for other clouds and SaaS tools sit in secret stores and keep working after they leak |
| Security | [Emergency access with no standing admins](patterns/break-glass-access/README.md) | Nobody has admin in production until 3 a.m., when nobody can get in, or an old shared key appears |
| Governance | [Catch changes made outside Terraform](patterns/console-change-detection/README.md) | Someone changes production in the console, and nobody knows until the next apply reverts it |
| Resilience | [Cells with VPC Lattice](patterns/cells-with-vpc-lattice/README.md) | One bad deploy or one heavy tenant takes down every customer at once |
| Resilience | [Lose an Availability Zone every week](patterns/weekly-az-evacuation/README.md) | "Multi-AZ" is never tested until a zone really fails |
| Multi-tenant | [Stop one tenant from delaying everyone](patterns/fair-queues/README.md) | One tenant's bulk import fills a shared queue, and every other tenant waits |
| Delivery and cost | [Preview environments that delete themselves](patterns/self-deleting-previews/README.md) | Forgotten preview stacks keep costing money, and failed teardowns leave orphans behind |

## Approaches

Each topic compares the main ways to solve each decision, side by side: a table, then one diagram per option with when to choose it and what to watch out for. Some topics add patterns that solve one specific problem.

| Service | Topic | Decision | Options compared |
|---|---|---|---|
| EKS | Deployment architectures | [Compute: what runs your pods](eks/deployment-architectures/README.md#compute-what-runs-your-pods) | A. Managed node groups with Cluster Autoscaler, B. EKS Auto Mode, C. Fargate profiles, D. Karpenter with Spot and On-Demand pools |
| EKS | Deployment architectures | [Delivery: how releases reach the cluster](eks/deployment-architectures/README.md#delivery-how-releases-reach-the-cluster) | A. Push from a pipeline, B. GitOps with Argo CD, C. Canary releases with Argo Rollouts |
| EKS | Networking | [Exposing services](eks/networking/README.md#exposing-services) | A. ALB Ingress with the Load Balancer Controller, B. NLB for TCP, UDP and PrivateLink, C. VPC Lattice with the Gateway API Controller |
| EKS | Networking | [Canary releases through the VPC Lattice gateway](eks/networking/vpc-lattice-gateway/README.md) | Tested pattern: Argo Rollouts with the AWS Gateway API Controller |
| EKS | Networking | [Pod IP addresses](eks/networking/README.md#pod-ip-addresses) | A. Prefix delegation, B. Custom networking with a secondary CIDR, C. IPv6 cluster |
| EKS | Storage | [Where pod data lives](eks/storage/README.md#where-pod-data-lives) | A. EBS volumes per pod (StatefulSet), B. EFS with the EFS CSI driver, C. FSx for Lustre linked to S3, D. Mountpoint for Amazon S3 CSI driver |
| EKS | Security | [Pod identity: how pods get AWS credentials](eks/security/README.md#pod-identity-how-pods-get-aws-credentials) | A. EKS Pod Identity, B. IAM roles for service accounts (IRSA) |
| EKS | Security | [Secrets: how values reach the pod](eks/security/README.md#secrets-how-values-reach-the-pod) | A. External Secrets Operator, B. Secrets Store CSI Driver with ASCP, C. Workload Credentials Provider sidecar |
| EKS | Security | [More patterns](eks/security/README.md#more-patterns-real-problems-and-how-to-solve-them) | Run only images you built and scanned |
| ECS | Deployment architectures | [Release: how a new version goes live](ecs/deployment-architectures/README.md#release-how-a-new-version-goes-live) | A. Rolling update with circuit breaker, B. Built-in blue/green, C. Built-in canary and linear |
| ECS | Deployment architectures | [Capacity: what the tasks run on](ecs/deployment-architectures/README.md#capacity-what-the-tasks-run-on) | A. Fargate with Fargate Spot, B. EC2 Auto Scaling group capacity provider, C. ECS Managed Instances |
| ECS | Deployment architectures | [More patterns](ecs/deployment-architectures/README.md#more-patterns-real-problems-and-how-to-solve-them) | Scale workers with the queue backlog, Run nightly jobs without an always-on server |
| ECS | Networking | [Inbound: how clients reach the service](ecs/networking/README.md#inbound-how-clients-reach-the-service) | A. One ALB for many services, B. API Gateway with a VPC link |
| ECS | Networking | [Service to service](ecs/networking/README.md#service-to-service) | A. Service Connect, B. VPC Lattice |
| ECS | Networking | [More patterns](ecs/networking/README.md#more-patterns-real-problems-and-how-to-solve-them) | Run tasks in private subnets without NAT |
| ECS | Storage | [Where task data lives](ecs/storage/README.md#where-task-data-lives) | A. Ephemeral volume shared by containers, B. EBS volume per task, C. EFS shared by tasks, D. S3 with presigned URLs |
| ECS | Security | [Secrets: how values reach the task](ecs/security/README.md#secrets-how-values-reach-the-task) | A. Inject secrets at task start, B. Workload Credentials Provider sidecar |
| ECS | Security | [More patterns](ecs/security/README.md#more-patterns-real-problems-and-how-to-solve-them) | Three roles, three jobs, ECS Exec instead of SSH, Detect a compromised task and contain it |
| Lambda | Deployment architectures | [Invocation: how events reach the function](lambda/deployment-architectures/README.md#invocation-how-events-reach-the-function) | A. Synchronous request and response, B. Asynchronous with destinations, C. Queue in front (SQS), D. Stream processing from Kinesis |
| Lambda | Deployment architectures | [Workflow: how functions work together](lambda/deployment-architectures/README.md#workflow-how-functions-work-together) | A. Orchestration with Step Functions, B. Choreography with EventBridge |
| Lambda | Deployment architectures | [More patterns](lambda/deployment-architectures/README.md#more-patterns-real-problems-and-how-to-solve-them) | Ship new function versions safely |
| Lambda | Networking | [Front door: how callers reach the function](lambda/networking/README.md#front-door-how-callers-reach-the-function) | A. CloudFront in front of a function URL, B. Private API Gateway, C. Lambda behind VPC Lattice |
| Lambda | Networking | [More patterns](lambda/networking/README.md#more-patterns-real-problems-and-how-to-solve-them) | Lambda in a VPC with endpoints, Connect Lambda to a relational database at scale |
| Lambda | Storage | [Where function data lives](lambda/storage/README.md#where-function-data-lives) | A. Ephemeral /tmp up to 10 GB, B. EFS mounted in Lambda, C. S3 claim check |
| Lambda | Storage | [More patterns](lambda/storage/README.md#more-patterns-real-problems-and-how-to-solve-them) | Make retried events safe to process twice |
| Lambda | Security | [Secrets: how values reach the function](lambda/security/README.md#secrets-how-values-reach-the-function) | A. Environment variables encrypted with KMS, B. Parameters and Secrets Lambda extension |
| Lambda | Security | [API auth: who may call the function](lambda/security/README.md#api-auth-who-may-call-the-function) | A. Cognito JWT authorizer, B. Lambda authorizer |
| Lambda | Security | [More patterns](lambda/security/README.md#more-patterns-real-problems-and-how-to-solve-them) | Keep SaaS tenants apart in one function, Protect a public webhook endpoint |

## Layout

```
.
├── README.md                     # this index
├── eks/
│   ├── README.md                 # service overview and topic index
│   ├── deployment-architectures/
│   │   ├── README.md
│   │   └── diagrams/
│   │       ├── eks-multi-region.drawio.svg      # overview diagram
│   │       ├── pattern-node-groups.drawio.svg   # one per option or pattern
│   │       ├── pattern-auto-mode.drawio.svg
│   │       └── ...
│   ├── networking/
│   │   └── vpc-lattice-gateway/  # a tested pattern with its own README
│   ├── storage/
│   └── security/
├── ecs/                          # same shape as eks/
├── lambda/                       # same shape as eks/
├── patterns/                     # cross-service patterns, one folder each
│   ├── README.md                 # index with a category per pattern
│   ├── egress-control/
│   ├── break-glass-access/
│   └── ...
└── scripts/
    └── check-diagrams.py         # checks images exist and are editable
```

## Adding a service

1. Create a top-level folder named after the service, for example `ecs/`.
2. Add `ecs/README.md` with a short overview and a table of its topics.
3. Add one folder per topic, each with a `README.md` and a `diagrams/` folder. Save diagrams as `.drawio.svg` (see below) and embed them in the README.
4. Add a row to the Services table above.

Each topic README follows the same shape: what the decision is, the options, a comparison table, a short "how to choose" section, then "Approaches compared": each decision with a comparison table and one diagram per option, plus patterns that each solve one real problem.

## Adding a pattern

1. Create `patterns/<short-name>/` with a `README.md` and a `diagrams/` folder.
2. Add a row to the table in [`patterns/README.md`](patterns/README.md) and to the Cross-service patterns table above, with its category.

Don't create a new top-level folder for a pattern. Categories are labels in the tables, not folders.

## Diagrams

Every diagram is a `.drawio.svg` file built with [draw.io](https://www.drawio.com/) and the official AWS architecture icons (the `mxgraph.aws4` library). The file is an SVG image with the draw.io diagram embedded inside it, so:

- GitHub renders it like any image.
- You can open the same file in draw.io desktop, [app.diagrams.net](https://app.diagrams.net/) or the VS Code Draw.io Integration extension, edit it, and save. There is no separate source file to keep in sync.

The diagrams follow the AWS reference architecture style: a title, AWS Cloud and Region boundaries, service icons in coloured category cards, numbered steps, and a "How it works" legend.

Run the check before committing:

```
python3 scripts/check-diagrams.py
```

It fails if a README points to a missing image or a `.drawio.svg` has lost its embedded diagram. The same check runs in GitHub Actions on every push.

## Accuracy

AWS changes quickly. These guides reflect AWS as of December 2026. If something is out of date, open an issue or a pull request.

## License

[MIT](LICENSE)
