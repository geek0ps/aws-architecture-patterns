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

## Patterns: real problems and how this solves them

### Scale workers with the queue backlog

**Problem.** Jobs arrive in bursts. A fixed number of workers is too slow at peak and idle most of the day.

**Solution.** An SQS queue in front of an ECS service on Fargate Spot. Target tracking on backlog per task (queue depth divided by running tasks, with metric math) adds tasks when the queue grows and removes them when it drains. Messages that fail five times move to a dead-letter queue.

![An ECS worker service on Fargate Spot polls SQS and scales on backlog per task; poison messages go to a dead-letter queue](diagrams/pattern-queue-workers.drawio.svg)

**Watch out for**

- Make jobs safe to run twice: a stopped task's message comes back after the visibility timeout.
- The backlog metric needs Container Insights for RunningTaskCount.

### Run nightly jobs without an always-on server

**Problem.** Nightly reports run on an EC2 instance that is idle 22 hours a day. Jobs have no retries, and a crash fails silently.

**Solution.** EventBridge Scheduler starts a Step Functions workflow at a set time in a set time zone. Each step runs a Fargate task with the .sync integration, so the workflow waits for the task, retries on failure and enforces a timeout. A Catch sends failures to SNS.

![EventBridge Scheduler starts Step Functions, which runs extract and report tasks on Fargate and alerts SNS on failure](diagrams/pattern-scheduled-batch.drawio.svg)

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
