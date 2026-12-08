# AWS Architecture Patterns

Plain explanations of how to design workloads on AWS: the options each service gives you, the trade-offs between them, and diagrams of the common layouts.

Each service has its own folder. Inside it, each topic is a folder with a README and its diagrams. The guides explain choices; they are not step-by-step labs.

## Services

| Service | Topics |
|---------|--------|
| [Amazon EKS](eks/README.md) | [Deployment architectures](eks/deployment-architectures/README.md) · [Networking](eks/networking/README.md) · [Storage](eks/storage/README.md) · [Security](eks/security/README.md) |
| [Amazon ECS](ecs/README.md) | [Deployment architectures](ecs/deployment-architectures/README.md) · [Networking](ecs/networking/README.md) · [Storage](ecs/storage/README.md) · [Security](ecs/security/README.md) |
| [AWS Lambda](lambda/README.md) | [Deployment architectures](lambda/deployment-architectures/README.md) · [Networking](lambda/networking/README.md) · [Storage](lambda/storage/README.md) · [Security](lambda/security/README.md) |

## Patterns

Each topic ends with two patterns: a real problem, the architecture that solves it, a diagram, and what to watch out for.

| Service | Topic | Pattern | Problem it solves |
|---|---|---|---|
| EKS | Deployment architectures | [Cut compute cost with Spot](eks/deployment-architectures/README.md#cut-compute-cost-with-spot) | Batch and web workloads run on On-Demand nodes sized for peak. Most of the compute bill pays for idle or overpriced capacity. |
| EKS | Deployment architectures | [Run many clusters from one Git repository](eks/deployment-architectures/README.md#run-many-clusters-from-one-git-repository) | Each team builds clusters and cloud resources by hand. Settings drift between dev and prod, and nobody can say what is deployed where. |
| EKS | Networking | [Stop running out of pod IP addresses](eks/networking/README.md#stop-running-out-of-pod-ip-addresses) | Every pod takes a VPC IP. The VPC got a /22 from the corporate IP plan, the subnets are full, and new pods are stuck in ContainerCreating. |
| EKS | Networking | [Connect services across clusters and accounts](eks/networking/README.md#connect-services-across-clusters-and-accounts) | Services in different clusters, VPCs and accounts need to call each other. The VPC CIDRs overlap, and peering every pair of VPCs does not scale. |
| EKS | Storage | [Run a database on EKS without losing data](eks/storage/README.md#run-a-database-on-eks-without-losing-data) | A team runs PostgreSQL on Kubernetes. Losing a node or an AZ must not lose data, and they need backups they can restore into another cluster. |
| EKS | Storage | [Keep GPUs busy with data from S3](eks/storage/README.md#keep-gpus-busy-with-data-from-s3) | GPU nodes are the most expensive part of the cluster, but they sit idle waiting for data. Copying terabytes from S3 to every node before each run is slow. |
| EKS | Security | [Give each app only the AWS access it needs](eks/security/README.md#give-each-app-only-the-aws-access-it-needs) | Every pod uses the node's IAM role, so a bug in any pod can read every bucket and table the node can reach. |
| EKS | Security | [Run only images you built and scanned](eks/security/README.md#run-only-images-you-built-and-scanned) | Anyone with deploy access can run any public image. A compromised base image or a typo in a tag would go straight to production. |
| ECS | Deployment architectures | [Scale workers with the queue backlog](ecs/deployment-architectures/README.md#scale-workers-with-the-queue-backlog) | Jobs arrive in bursts. A fixed number of workers is too slow at peak and idle most of the day. |
| ECS | Deployment architectures | [Run nightly jobs without an always-on server](ecs/deployment-architectures/README.md#run-nightly-jobs-without-an-always-on-server) | Nightly reports run on an EC2 instance that is idle 22 hours a day. Jobs have no retries, and a crash fails silently. |
| ECS | Networking | [Let services find and call each other](ecs/networking/README.md#let-services-find-and-call-each-other) | Every microservice has its own internal load balancer, which costs money and adds a hop. Names are hard-coded, and one slow service causes timeouts everywhere. |
| ECS | Networking | [Run tasks in private subnets without NAT](ecs/networking/README.md#run-tasks-in-private-subnets-without-nat) | Tasks in private subnets pull images and send logs through NAT gateways. NAT data charges are a large part of the bill, and security wants no internet path at all. |
| ECS | Storage | [Share uploaded files between tasks](ecs/storage/README.md#share-uploaded-files-between-tasks) | A CMS saves user uploads on the task's local disk. When the service scales or a task is replaced, files vanish or exist on only one task. |
| ECS | Storage | [Give each task a large, fast scratch disk](ecs/storage/README.md#give-each-task-a-large-fast-scratch-disk) | Each transcoding job needs hundreds of GB of fast scratch space. Fargate ephemeral storage stops at 200 GiB, and a shared file system is slow and costly for scratch data. |
| ECS | Security | [Rotate database passwords without redeploying](ecs/security/README.md#rotate-database-passwords-without-redeploying) | Database passwords sit in environment variables in task definitions. Rotating one means a redeploy, so nobody rotates them. |
| ECS | Security | [Detect a compromised task and contain it](ecs/security/README.md#detect-a-compromised-task-and-contain-it) | A vulnerable dependency lets an attacker run a crypto miner in a container. Nobody notices for weeks, and when they do, the task and its logs are gone. |
| Lambda | Deployment architectures | [Process upload spikes without losing events](lambda/deployment-architectures/README.md#process-upload-spikes-without-losing-events) | Upload spikes overwhelm the downstream database, and files that fail processing are silently dropped. |
| Lambda | Deployment architectures | [Ship new function versions safely](lambda/deployment-architectures/README.md#ship-new-function-versions-safely) | Every deploy replaces the function for all users at once. A bad release takes the API down until someone notices and redeploys the old code. |
| Lambda | Networking | [Connect Lambda to a relational database at scale](lambda/networking/README.md#connect-lambda-to-a-relational-database-at-scale) | A traffic spike scales Lambda to hundreds of environments. Each opens its own connection, the database hits max_connections, and requests fail. |
| Lambda | Networking | [An internal API the internet cannot reach](lambda/networking/README.md#an-internal-api-the-internet-cannot-reach) | An internal API must be reachable from the corporate network and VPCs, never from the internet, and the team does not want to run servers or load balancers. |
| Lambda | Storage | [Pass large payloads between functions](lambda/storage/README.md#pass-large-payloads-between-functions) | Payloads are several MB, but EventBridge events and Step Functions state are limited to 256 KB. Large messages fail or must be split. |
| Lambda | Storage | [Make retried events safe to process twice](lambda/storage/README.md#make-retried-events-safe-to-process-twice) | SQS delivers at least once. After a timeout, the same payment message is processed twice and the customer is charged twice. |
| Lambda | Security | [Keep SaaS tenants apart in one function](lambda/security/README.md#keep-saas-tenants-apart-in-one-function) | A SaaS app runs every tenant in the same function. Cached data or a query bug could leak one tenant's data to another, but a function per tenant does not scale. |
| Lambda | Security | [Protect a public webhook endpoint](lambda/security/README.md#protect-a-public-webhook-endpoint) | A public webhook URL accepts any POST. Attackers can forge or flood events, and slow processing makes the sender time out and retry. |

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
│   │       ├── pattern-spot-cost.drawio.svg     # one per pattern
│   │       └── pattern-gitops-fleet.drawio.svg
│   ├── networking/
│   ├── storage/
│   └── security/
├── ecs/                          # same shape as eks/
├── lambda/                       # same shape as eks/
└── scripts/
    └── check-diagrams.py         # checks images exist and are editable
```

## Adding a service

1. Create a top-level folder named after the service, for example `ecs/`.
2. Add `ecs/README.md` with a short overview and a table of its topics.
3. Add one folder per topic, each with a `README.md` and a `diagrams/` folder. Save diagrams as `.drawio.svg` (see below) and embed them in the README.
4. Add a row to the Services table above.

Each topic README follows the same shape: what the decision is, the options, a comparison table, a short "how to choose" section, and patterns that each solve one real problem.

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
