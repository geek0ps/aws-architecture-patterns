# Stop one tenant's bulk import from delaying everyone else

All your tenants share one queue. One of them uploads two million rows. How long does everyone else wait?

> **Status:** this is a reference design based on AWS documentation as of December 2026. It has not been deployed end to end. [Prove these first](#prove-these-first) lists what to test before you build on it.

![Two tenants call API Gateway, where each has its own usage plan. A function puts each message on an SQS fair queue with the tenant ID as the message group. Workers on Fargate receive quiet tenants' messages first, scale on the age of messages in quiet groups, and log the tenant ID so a Contributor Insights alarm can name the noisy tenant](diagrams/fair-queues.drawio.svg)

## The problem

A shared queue is first in, first out, more or less. That is fair when every tenant sends a little. It stops being fair when one tenant sends a lot:

- one tenant's import puts a million messages ahead of everyone else's;
- autoscaling on queue depth adds hundreds of workers for that one tenant, and the database behind them suffers;
- support hears from every customer except the one causing it.

The usual fixes have costs. A queue per tenant means hundreds of queues to create and poll. FIFO message groups keep per-tenant order, but only one message per group is in flight at a time, which slows large tenants down for no reason.

## Options

| Option | Quiet tenants protected | Setup per tenant | Keeps throughput for big tenants | Gap |
|---|---|---|---|---|
| One standard queue | No | None | Yes | First come, first served |
| A queue per tenant | Yes | A queue, plus workers that poll many queues | Yes | Hundreds of queues, uneven polling |
| FIFO queue, a message group per tenant | Partly | None | No: one in flight per group, in order | Built for ordering, not fairness |
| Separate queues for large and small tenants | Partly | Sorting tenants into tiers | Yes | A small tenant can still swamp its tier |
| **Standard queue with fair queues** | Yes | None | Yes | Needs enough concurrent workers; see below |

**Choose this design when** many tenants share asynchronous work, order within a tenant doesn't matter, and quiet tenants waiting is the problem you need to fix.

## How it works

1. **Throttle at the door.** Each tenant calls a REST API in API Gateway with its own API key, in a usage plan with its own rate, burst and daily quota. A runaway client gets `429 Too Many Requests` instead of filling the queue. API keys identify a tenant; authenticate callers separately, for example with a JWT authorizer.
2. **Mark every message with its tenant.** The producer sends to a standard queue with `MessageGroupId` set to the tenant ID. That is all fair queues need: there is no setting to turn on.
3. **Quiet tenants go first.** SQS marks a tenant as noisy when it holds more than about 10% of the messages in flight (and at least 30 of them), or more than about 10% of recent processing time. While a tenant is noisy, workers receive other tenants' messages first. Nothing is dropped: the noisy tenant's messages wait a little longer and are processed as soon as no quiet ones are waiting.
4. **Scale on what quiet tenants feel.** Scale workers on `ApproximateAgeOfOldestMessageInQuietGroups`, not on total queue depth. One tenant's import then grows its own wait, not your worker fleet and your database load.
5. **Know who is noisy.** Alarm when `ApproximateNumberOfNoisyGroups` stays above zero for 15 minutes. SQS doesn't say which tenant is noisy, so workers log the tenant ID and processing time, and a CloudWatch Contributor Insights rule names the top tenants.

## Signals to use

| Metric | Use it for |
|---|---|
| `ApproximateAgeOfOldestMessageInQuietGroups` | Scaling and the quiet-tenant SLO |
| `ApproximateNumberOfNoisyGroups` | Alarming that fairness is active |
| `ApproximateNumberOfMessagesVisible` minus `ApproximateNumberOfMessagesVisibleInQuietGroups` | The noisy tenants' backlog |
| Contributor Insights on worker logs | Which tenant it is |

## Watch out for

- **Fair queues need concurrency.** The in-flight test works only when many messages are processed at once. With Lambda as the consumer, in-flight messages depend on both concurrency and batch size, so size them together.
- **Fair queues don't throttle.** A noisy tenant still gets its work done, just later, and still loads your database. Per-tenant limits at the API and, if needed, in the workers are what cap it.
- **Messages without a `MessageGroupId`** are each treated as their own tenant. Set it on every message.
- **`MessageGroupId` means something else on FIFO queues.** There it sets ordering. Fair queues are a standard-queue feature.
- **Usage plans are REST API only.** HTTP APIs don't have them, and AWS describes usage plan throttling as best effort. Don't rely on it for billing or security.
- **Keep retries from becoming noise.** A message that fails over and over counts toward its tenant's processing time. A dead-letter queue after a few attempts keeps one bad message from marking a tenant as noisy.

## Prove these first

1. **A real import.** Send a large backlog for one tenant while a second sends a steady trickle. Compare the second tenant's wait with and without `MessageGroupId`.
2. **Your worker count.** Find the smallest number of concurrent workers at which the noisy tenant is detected.
3. **Scaling.** Check that scaling on quiet-group age keeps the fleet steady during one tenant's import, and still scales when every tenant gets busy.

## Cost

Fair queues are part of standard queues. The other parts are API Gateway requests, the workers and a Contributor Insights rule. Scaling on quiet-group age can lower worker cost during single-tenant spikes. Check current [SQS](https://aws.amazon.com/sqs/pricing/) and [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/) pricing.

## Further reading

- [Amazon SQS fair queues](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-fair-queues.html)
- [How fair queues work](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-fair-queues-detailed.html)
- [Building resilient multi-tenant systems with SQS fair queues](https://aws.amazon.com/blogs/compute/building-resilient-multi-tenant-systems-with-amazon-sqs-fair-queues/)
- [API Gateway usage plans](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-api-usage-plans.html)
- [CloudWatch Contributor Insights](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/ContributorInsights.html)
