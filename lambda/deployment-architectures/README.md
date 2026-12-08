# Lambda deployment architectures

Lambda now has three function types and two compute options. Four decisions shape a Lambda workload:

1. Which function type: Event Function, Web Function or MicroVM.
2. Which compute: default Lambda compute or Lambda Managed Instances.
3. How long-running work is structured: one invocation, a durable function or Step Functions.
4. How new versions reach production.

![Lambda deployment: browsers reach a Web Function through CloudFront; a mobile app calls API Gateway, which invokes a live alias split 90/10 between two versions while CodeDeploy shifts weights; SQS feeds an Event Function on Managed Instances; EventBridge starts a durable function that runs a code step in a Lambda MicroVM](diagrams/lambda-deployment.drawio.svg)

## 1. Function types

| | Event Function | Web Function | MicroVM |
|---|---|---|---|
| **What it is** | The classic Lambda function: a handler called once per event | An ordinary HTTP server listening on a port | A Firecracker VM that keeps its memory and disk state, one per session or job |
| **Invoked by** | Event sources, API Gateway, function URLs, the SDK | Its own HTTPS endpoint | Its own endpoint, or the MicroVM API |
| **Requests per environment** | One at a time (default compute) | Up to 128 at once (default 64) | – |
| **Duration** | Up to 30 minutes | Request timeout 30 seconds by default, 3 to 900 seconds | Up to 8 hours, including time suspended |
| **Billing** | Requests plus GB-seconds | Active CPU time | Compute while running; only snapshot storage while suspended |
| **Good for** | Event processing, glue code, APIs | Existing web apps and frameworks, APIs with many concurrent requests | Running untrusted or generated code, long interactive sessions |

**Web Functions** run a normal web framework without an adapter. Endpoints are HomeRegion, MultiRegion or PerRegion, with `IamAuth` or `ApplicationManaged` auth. They reach a VPC through an egress network connector (HomeRegion only) and don't support PrivateLink. At launch they support Node.js 24 and 26, with Python 3.15 in preview.

## 2. Compute: default or Managed Instances

| | Default Lambda compute | Lambda Managed Instances |
|---|---|---|
| **Where it runs** | AWS-managed fleet | EC2 instances in your account, managed by Lambda through a capacity provider |
| **Concurrency per environment** | One request | Many requests at once |
| **Size** | Up to 10,240 MB memory | Up to 32 GB and 16 vCPU per environment, optional GPUs (`AcceleratorConfig`) |
| **Scaling** | From zero, per request | Starts with 3 instances by default; scales on load |
| **Pricing** | Per request and GB-second | EC2 price (Savings Plans apply) plus a management fee |
| **Cold starts** | Yes, reduced by SnapStart or provisioned concurrency | Rare, instances stay warm |

### How to choose

- **Spiky, unpredictable or low traffic:** default compute. You pay nothing when idle.
- **Steady, high-volume traffic:** Managed Instances. Multi-concurrency and EC2 pricing usually cost less at high utilisation.
- **Needs a GPU:** Managed Instances.
- **Web app with many simultaneous requests:** a Web Function.

## 3. Long-running work

| Option | What it does | Use it when |
|--------|-------------|-------------|
| **One invocation** | Up to 30 minutes | The job fits in one run |
| **Durable functions** | Write a workflow as ordinary code. Lambda checkpoints each step and replays after a wait or failure. Workflows can run for up to a year | Multi-step processes in code: order handling, approvals, agent loops |
| **AWS Step Functions** | Visual state machine calling Lambda and 200+ AWS services | Workflows that call many AWS services directly or need a visual audit trail |

Durable functions don't pay for compute while they wait.

## 4. Releases: versions and aliases

- **Publish a version** for every release. Versions are immutable.
- **Callers use an alias** (for example `live`), never `$LATEST`.
- **Weighted aliases** send a share of traffic to the new version. **CodeDeploy** automates canary or linear shifts and rolls back on CloudWatch alarms.
- Deploy with infrastructure as code: AWS SAM, CDK or Terraform.

## Concurrency and cold starts

- Each Region has a concurrency limit (1,000 by default). **Reserved concurrency** guarantees capacity for one function and caps it.
- **Provisioned concurrency** keeps environments initialised for predictable latency.
- **SnapStart** restores from a snapshot of an initialised environment. Supported for Java 11+, Python 3.12+ and .NET 8+. It doesn't work with provisioned concurrency, EFS, S3 Files or `/tmp` above 512 MB.
- **Tenant isolation mode** keeps separate environments per tenant. See [security](../security/README.md).

## Runtimes

Use a managed runtime where you can. AWS patches it. For other languages, **bring your own language** with the OS-only runtime, or use a **customer-managed runtime** that you publish and patch yourself.

## Approaches compared

Two decisions shape a serverless app: how each function is invoked, and how several functions work together.

### Invocation: how events reach the function

The invocation model decides retries, ordering, backpressure and where failures go.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Synchronous request and response](#option-a-synchronous-request-and-response) | Someone is waiting for the answer: APIs, form submits, lookups. | API Gateway's integration timeout (29 seconds by default) caps the request. |
| [B. Asynchronous with destinations](#option-b-asynchronous-with-destinations) | Nobody waits for the result: processing uploads, reacting to events. | Make the function idempotent; retries can run it more than once. |
| [C. Queue in front (SQS)](#option-c-queue-in-front-sqs) | Spikes must not overwhelm downstream systems and no event may be lost. | Processing is asynchronous. If users need an answer in the same request, this is the wrong pattern. |
| [D. Stream processing from Kinesis](#option-d-stream-processing-from-kinesis) | Order matters per key and volume is high: telemetry, clickstreams, change data. | One bad record can stall a shard until retries run out; set retry limits and maximum record age. |

#### Option A: Synchronous request and response

![Web clients call API Gateway and internal services call a function URL; the function answers within the timeout, helped by provisioned concurrency](diagrams/pattern-sync-api.drawio.svg)

**How it works.** API Gateway or a function URL invokes the function and waits for the answer. Lambda does not retry; errors go straight back to the caller.

**Choose it when.** Someone is waiting for the answer: APIs, form submits, lookups.

**Watch out for**

- API Gateway's integration timeout (29 seconds by default) caps the request.
- Cold starts show up as latency; use provisioned concurrency or SnapStart where it matters.

#### Option B: Asynchronous with destinations

![S3 and EventBridge invoke a function asynchronously; Lambda queues and retries, then sends results to an EventBridge bus or failures to SQS](diagrams/pattern-async-destinations.drawio.svg)

**How it works.** S3, SNS and EventBridge invoke asynchronously. Lambda queues the event, retries failures twice, and sends the outcome to a success or failure destination with the error details.

**Choose it when.** Nobody waits for the result: processing uploads, reacting to events.

**Watch out for**

- Make the function idempotent; retries can run it more than once.
- There is no backpressure: a spike runs at full concurrency against downstream systems.

#### Option C: Queue in front (SQS)

![S3 events go to SQS; Lambda processes batches with a concurrency cap, writes to DynamoDB and S3, and failures go to a DLQ with an alarm](diagrams/pattern-buffered-events.drawio.svg)

**How it works.** S3 sends events to SQS, and Lambda polls the queue in batches. Maximum concurrency on the event source mapping caps how hard the function hits the database. Partial batch responses retry only failed messages, and messages that fail five times go to a dead-letter queue with an alarm.

**Choose it when.** Spikes must not overwhelm downstream systems and no event may be lost.

**Watch out for**

- Processing is asynchronous. If users need an answer in the same request, this is the wrong pattern.
- Make processing idempotent: SQS can deliver a message more than once.

#### Option D: Stream processing from Kinesis

![An event source mapping polls Kinesis shards in order, sends batches to an aggregate function, bisects failing batches and records failures in S3](diagrams/pattern-stream-processing.drawio.svg)

**How it works.** An event source mapping reads each Kinesis shard (or DynamoDB stream) in order and invokes the function with batches. Bisect on error and partial batch responses isolate bad records, and an on-failure destination records what was skipped.

**Choose it when.** Order matters per key and volume is high: telemetry, clickstreams, change data.

**Watch out for**

- One bad record can stall a shard until retries run out; set retry limits and maximum record age.
- Alarm on IteratorAge to catch processing falling behind.

### Workflow: how functions work together

A central workflow calls each step in order. Choreography lets each service react to events on its own.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Orchestration with Step Functions](#option-a-orchestration-with-step-functions) | Steps depend on each other, need retries and timeouts, or must be undone on failure. | Standard workflows are billed per state transition; Express is cheaper for short, high-volume flows. |
| [B. Choreography with EventBridge](#option-b-choreography-with-eventbridge) | Many teams react to the same events, and no step needs another's result. | Nobody sees the whole flow; add tracing and an event catalogue. |

#### Option A: Orchestration with Step Functions

![API Gateway starts a Step Functions workflow that reserves stock, charges the card, saves the order directly in DynamoDB, and releases stock if payment fails](diagrams/pattern-step-functions.drawio.svg)

**How it works.** A Step Functions workflow calls each step in order, with retries, timeouts and branches defined in one place. Steps are Lambda functions or direct AWS service calls; a Catch runs compensations.

**Choose it when.** Steps depend on each other, need retries and timeouts, or must be undone on failure.

**Watch out for**

- Standard workflows are billed per state transition; Express is cheaper for short, high-volume flows.
- The state machine becomes a shared contract; version it like code.

#### Option B: Choreography with EventBridge

![The orders function publishes OrderPlaced to a custom bus; rules deliver it to inventory, email, analytics and another account, with an archive and DLQs](diagrams/pattern-eventbridge-choreography.drawio.svg)

**How it works.** Services publish facts to an event bus, and each consumer owns a rule that delivers matching events to its target. Producers never call consumers, and an archive allows replay.

**Choose it when.** Many teams react to the same events, and no step needs another's result.

**Watch out for**

- Nobody sees the whole flow; add tracing and an event catalogue.
- Event shapes become contracts; use the schema registry and version events.

### More patterns: real problems and how to solve them

#### Ship new function versions safely

![API Gateway calls the live alias, which CodeDeploy shifts from version 41 to 42 with a canary, a pre-traffic hook and alarm rollback](diagrams/pattern-canary-alias.drawio.svg)

**Problem.** Every deploy replaces the function for all users at once. A bad release takes the API down until someone notices and redeploys the old code.

**Solution.** Clients call an alias, never a version. CodeDeploy publishes the new version, runs a pre-traffic test against it, shifts 10% of traffic for five minutes, then the rest. If an alarm fires, it sets the alias back to the old version.

**Watch out for**

- Both versions run side by side during the shift, so schema and API changes must be backward compatible.
- Alarms need enough traffic in five minutes to be meaningful; choose the canary size accordingly.
## Checklist

- [ ] Function type matches the workload: Event, Web or MicroVM
- [ ] Managed Instances for steady high-volume or GPU work
- [ ] Durable functions or Step Functions for multi-step workflows
- [ ] Every release published as a version; callers use an alias; CodeDeploy canary with alarms
- [ ] Reserved concurrency on critical functions; SnapStart or provisioned concurrency where latency matters
- [ ] Runtimes upgraded before deprecation
