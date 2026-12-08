# ECS deployment architectures

Three decisions shape an ECS platform:

1. What runs your tasks: Fargate, Fargate Spot, ECS Managed Instances or EC2.
2. How a new version reaches production: rolling, blue/green, canary or linear.
3. How you spread across Availability Zones, Regions and accounts.

![ECS deployment: users reach an ALB with production and test listeners; an ECS service runs blue and green revisions with a 10% canary; a capacity provider strategy places tasks on Fargate, Fargate Spot and ECS Managed Instances; a Lambda lifecycle hook validates green; CloudWatch alarms trigger rollback](diagrams/ecs-deployment.drawio.svg)

*One service, two revisions. The capacity provider strategy decides where tasks run; the deployment strategy decides how traffic moves to the new revision.*

## 1. Compute

| | Fargate | Fargate Spot | ECS Managed Instances | EC2 (Auto Scaling group) |
|---|---|---|---|---|
| **Who runs the hosts** | AWS. No instances visible | AWS | AWS, on EC2 instances in your account | You |
| **Patching** | Automatic | Automatic | Automatic, every 14 days. Instances are replaced within 14 to 21 days | You build and roll AMIs |
| **Task size** | Up to 32 vCPU and 244 GiB (Linux) | Same as Fargate | Any instance size | Any instance size |
| **GPUs, privileged containers** | No | No | Yes | Yes |
| **Custom AMIs, daemons on the host** | No | No | No | Yes |
| **Interruption** | No | Two-minute warning | No | Only if you use Spot |
| **Price** | Per vCPU and GB per second | Up to 70% off Fargate | EC2 price plus a management fee | EC2 price |

A **capacity provider strategy** splits a service's tasks between providers. `base` sets a minimum number of tasks on one provider; `weight` shares out the rest. For example, base 2 on Fargate and weight 1:3 between Fargate and Fargate Spot keeps two tasks on On-Demand and puts three of every four extra tasks on Spot.

### How to choose

- **Default:** Fargate. Nothing to patch, scales per task.
- **Interruptible work** (queue workers, batch, dev environments): add Fargate Spot with a base on Fargate.
- **GPUs, more than 32 vCPU, privileged mode, or steady high utilisation:** ECS Managed Instances. You get EC2 choice and pricing without running the fleet.
- **Custom AMIs, host agents or special kernels:** EC2 launch type with an Auto Scaling group capacity provider and managed scaling.

### Express Mode

ECS Express Mode creates a production-ready web service from a container image in one step: a Fargate service, an ALB (shared by up to 25 Express services), an ACM certificate, autoscaling and canary deployments. Use it to get a service running fast; the resources it creates are normal ECS resources you can change later.

## 2. Deployment strategies

ECS deploys natively; you don't need CodeDeploy.

| Strategy | How traffic moves | Rollback | Use it when |
|----------|-------------------|----------|-------------|
| **Rolling** | Replaces tasks in batches, controlled by `minimumHealthyPercent` and `maximumPercent` | Deployment circuit breaker rolls back failed deployments | Default. Fine for most internal services |
| **Blue/green** | Starts the full green revision, tests it on a test listener, then switches all traffic | Instant: traffic goes back to blue during the bake time | You want to test the new version with real infrastructure before users see it |
| **Canary** | Sends a small share (for example 10%) to green, waits, then shifts the rest | Automatic on alarm | Changes that might fail only under real traffic |
| **Linear** | Shifts traffic in equal steps (for example 10% every few minutes) | Automatic on alarm | Gradual rollout with several checkpoints |

Blue/green, canary and linear work with ALB, NLB and Service Connect. All three support:

- **Lifecycle hooks:** a Lambda function runs at stages such as after the test listener is ready or before production traffic shifts. It can run smoke tests and fail the deployment.
- **Bake time:** blue keeps running after the shift so rollback is instant.
- **Alarms:** CloudWatch alarms on error rate or latency trigger automatic rollback.

Deploy images by digest, not by tag, so the revision you tested is the one that runs.

## 3. Availability Zones, Regions and accounts

- **Multi-AZ:** give the service subnets in three AZs. ECS spreads tasks across AZs by default (`spread` on `attribute:ecs.availability-zone`). Run at least three tasks so losing an AZ leaves two.
- **Multi-Region:** run the same service in a second Region from the same infrastructure code. Route 53 or Global Accelerator picks the Region. As with any platform, the hard part is the data layer: use DynamoDB global tables or Aurora Global Database.
- **Accounts:** put each environment (`dev`, `staging`, `prod`) in its own AWS account. Clusters are free, so split clusters by environment or team when it helps permissions and cost reporting.

## Approaches compared

Two decisions shape an ECS service: how a new version replaces the old one, and what capacity the tasks run on.

### Release: how a new version goes live

ECS has rolling, blue/green, canary and linear deployments built in. All of them roll back on the circuit breaker or CloudWatch alarms.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Rolling update with circuit breaker](#option-a-rolling-update-with-circuit-breaker) | Most services: it needs nothing extra, and v1 and v2 can serve side by side for a few minutes. | Every user can hit v2 as soon as its first task is healthy; there is no test step. |
| [B. Built-in blue/green](#option-b-built-in-bluegreen) | You need to test the new version on real infrastructure before users see it, and want rollback in seconds. It replaces CodeDeploy for ECS. | You pay for double capacity during the deployment and bake time. |
| [C. Built-in canary and linear](#option-c-built-in-canary-and-linear) | A bad release should reach only a few users, and you have alarms that can judge the canary. | Low-traffic services may not produce enough canary requests to trip an alarm. |

#### Option A: Rolling update with circuit breaker

![ECS starts v2 tasks in the same target group, drains v1, and rolls back on the circuit breaker or CloudWatch alarms](diagrams/pattern-rolling-update.drawio.svg)

**How it works.** The default. ECS starts new tasks beside the old ones (maximumPercent 200), waits for health checks, then drains and stops the old tasks. The deployment circuit breaker and CloudWatch alarms roll back automatically.

**Choose it when.** Most services: it needs nothing extra, and v1 and v2 can serve side by side for a few minutes.

**Watch out for**

- Every user can hit v2 as soon as its first task is healthy; there is no test step.
- Rollback means another rolling deployment, which takes minutes.

#### Option B: Built-in blue/green

![ECS starts a green copy behind a test listener, runs Lambda lifecycle hooks, swaps production to green, and keeps blue for instant rollback](diagrams/pattern-blue-green.drawio.svg)

**How it works.** With the BLUE_GREEN strategy, ECS starts the full new revision, routes a test listener to it, runs your Lambda lifecycle hooks, then switches all production traffic at once. Blue keeps running during the bake time, so rollback is immediate.

**Choose it when.** You need to test the new version on real infrastructure before users see it, and want rollback in seconds. It replaces CodeDeploy for ECS.

**Watch out for**

- You pay for double capacity during the deployment and bake time.
- Needs an ALB or NLB with two target groups, Service Connect or VPC Lattice.

#### Option C: Built-in canary and linear

![ECS shifts 10 percent of ALB traffic to v2, checks alarms and lifecycle hooks, then shifts the rest](diagrams/pattern-canary-linear.drawio.svg)

**How it works.** ECS shifts part of production traffic to the new revision: a canary slice then the rest, or equal linear steps with a bake time between. CloudWatch alarms roll back, and lifecycle hooks can gate each step.

**Choose it when.** A bad release should reach only a few users, and you have alarms that can judge the canary.

**Watch out for**

- Low-traffic services may not produce enough canary requests to trip an alarm.
- Both versions serve at once, so schema changes must stay compatible.

### Capacity: what the tasks run on

Capacity providers decide where tasks land. A service can use a strategy that mixes them.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Fargate with Fargate Spot](#option-a-fargate-with-fargate-spot) | Stateless tasks that can stop at short notice: web tiers with a base, queue workers, CI jobs. | Spot capacity can be unavailable for a while; the base keeps the service up. |
| [B. EC2 Auto Scaling group capacity provider](#option-b-ec2-auto-scaling-group-capacity-provider) | You need GPUs, specific instance types or daemon tasks, or run large steady fleets where EC2 pricing wins. | You own the AMI, patching and the launch template. |
| [C. ECS Managed Instances](#option-c-ecs-managed-instances) | You want EC2 features (GPUs, large instances, bin packing) without running Auto Scaling groups, AMIs or patching. | There is a management fee on top of EC2, and no SSH. |

#### Option A: Fargate with Fargate Spot

![A capacity provider strategy keeps a base of tasks on Fargate and runs the rest on Fargate Spot, which can be reclaimed with a two-minute warning](diagrams/pattern-fargate-spot.drawio.svg)

**How it works.** A capacity provider strategy keeps a base number of tasks on Fargate On-Demand and splits the rest by weight onto Fargate Spot. Spot tasks get SIGTERM two minutes before they are reclaimed, and ECS replaces them.

**Choose it when.** Stateless tasks that can stop at short notice: web tiers with a base, queue workers, CI jobs.

**Watch out for**

- Spot capacity can be unavailable for a while; the base keeps the service up.
- Handle SIGTERM: finish or hand back in-flight work within two minutes.

#### Option B: EC2 Auto Scaling group capacity provider

![Managed scaling uses the CapacityProviderReservation metric to grow an Auto Scaling group of GPU instances until pending tasks fit](diagrams/pattern-ec2-capacity.drawio.svg)

**How it works.** ECS publishes a CapacityProviderReservation metric, and target tracking scales your Auto Scaling group to fit pending tasks. Managed termination protection and draining keep instances that still run tasks.

**Choose it when.** You need GPUs, specific instance types or daemon tasks, or run large steady fleets where EC2 pricing wins.

**Watch out for**

- You own the AMI, patching and the launch template.
- Bin-packing and placement strategies affect cost; review them.

#### Option C: ECS Managed Instances

![ECS chooses cost-effective or attribute-matched EC2 instances, packs tasks onto them, and patches by draining and replacing instances](diagrams/pattern-managed-instances.drawio.svg)

**How it works.** ECS launches EC2 instances in your account for your tasks: the cheapest general-purpose fit by default, or instances that match attributes such as GPUs. It packs many tasks per instance and patches by draining and replacing instances.

**Choose it when.** You want EC2 features (GPUs, large instances, bin packing) without running Auto Scaling groups, AMIs or patching.

**Watch out for**

- There is a management fee on top of EC2, and no SSH.
- Instances are replaced for patching, so tasks must handle being moved.

### More patterns: real problems and how to solve them

#### Scale workers with the queue backlog

![An ECS worker service on Fargate Spot polls SQS and scales on backlog per task; poison messages go to a dead-letter queue](diagrams/pattern-queue-workers.drawio.svg)

**Problem.** Jobs arrive in bursts. A fixed number of workers is too slow at peak and idle most of the day.

**Solution.** An SQS queue in front of an ECS service on Fargate Spot. Target tracking on backlog per task (queue depth divided by running tasks, with metric math) adds tasks when the queue grows and removes them when it drains. Messages that fail five times move to a dead-letter queue.

**Watch out for**

- Make jobs safe to run twice: a stopped task's message comes back after the visibility timeout.
- The backlog metric needs Container Insights for RunningTaskCount.

#### Run nightly jobs without an always-on server

![EventBridge Scheduler starts Step Functions, which runs extract and report tasks on Fargate and alerts SNS on failure](diagrams/pattern-scheduled-batch.drawio.svg)

**Problem.** Nightly reports run on an EC2 instance that is idle 22 hours a day. Jobs have no retries, and a crash fails silently.

**Solution.** EventBridge Scheduler starts a Step Functions workflow at a set time in a set time zone. Each step runs a Fargate task with the .sync integration, so the workflow waits for the task, retries on failure and enforces a timeout. A Catch sends failures to SNS.

**Watch out for**

- Fargate tasks take a little while to start. That is fine for batch, not for jobs that must run every few seconds.
- For many parallel jobs with queues and priorities, AWS Batch on Fargate may fit better.
## Checklist

- [ ] Fargate by default; Fargate Spot with a base for interruptible work; Managed Instances for GPUs or large tasks
- [ ] Services in three AZs with at least three tasks
- [ ] Deployment circuit breaker on; canary or blue/green with alarms for user-facing services
- [ ] Images deployed by digest
- [ ] Service auto scaling on CPU, memory or request count
- [ ] Separate accounts per environment
