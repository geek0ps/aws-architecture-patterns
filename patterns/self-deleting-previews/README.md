# Preview environments that delete themselves

You create a full environment for every pull request. Who deletes the ones nobody remembers?

> **Status:** this is a reference design based on AWS documentation as of December 2026. It has not been deployed end to end. [Prove these first](#prove-these-first) lists what to test before you build on it.

![When a pull request opens, CI applies a preview stack into a previews account and creates a one-time schedule at its expiry. The schedule, or the pull request closing, starts a teardown workflow that destroys the stack. A daily sweeper removes anything expired that escaped, an SCP enforces tags and limits, and a budget action blocks new previews when the month's budget is spent](diagrams/self-deleting-previews.drawio.svg)

## The problem

Preview environments let reviewers click through a change before it merges. They also pile up:

- pull requests are abandoned, and nobody closes them;
- `terraform destroy` fails halfway because a load balancer created by a Kubernetes controller is still attached, so the subnet can't be deleted;
- resources made outside Terraform, such as log groups created by Lambda, never get deleted at all;
- the bill arrives a month later.

Deleting on "pull request closed" isn't enough, because the close event is exactly what's missing for abandoned work. Each preview needs an end date from the moment it is born, and something that enforces it.

## Options

| Option | Cleans up abandoned previews | Cleans up partial teardowns | Keeps a preview someone still needs | Gap |
|---|---|---|---|---|
| Delete when the pull request closes | No | No | Yes | Abandoned pull requests live forever |
| Wipe the whole previews account every night | Yes | Yes | No | Every preview has to be rebuilt each morning |
| A namespace per pull request on a shared cluster | With a TTL controller | Mostly | Yes | Only covers what runs in Kubernetes |
| **An expiry on every preview, enforced four ways** | Yes | Yes | Yes, by extending the expiry | You build the workflow |

**Choose this design when** previews include real AWS resources (databases, queues, load balancers), not just pods. If previews are only Kubernetes workloads, a namespace per pull request with a TTL is simpler.

## How it works

1. **Create with an expiry.** When a pull request opens, CI runs `terraform apply` in a workspace named after it (`pr-123`) in a dedicated previews account. The AWS provider's `default_tags` stamp every resource with `preview-id`, `owner` and `expires-at` (for example three days ahead).
2. **Guardrails on the OU.** The previews account sits in its own organizational unit. An SCP refuses common create calls without the `preview-id` and `expires-at` tags, limits Regions and blocks large instance types.
3. **A schedule for the expiry.** CI creates a one-time EventBridge Scheduler schedule, `at(<expires-at>)`, that starts the teardown workflow. With `ActionAfterCompletion: DELETE`, the schedule removes itself after it runs. When the pull request closes or merges, CI starts the same workflow straight away and deletes the schedule. A `/keep 3d` comment moves both the tag and the schedule.
4. **Teardown in the right order.** A Step Functions workflow deletes the Kubernetes objects first (so controllers remove the load balancers and volumes they created), then runs `terraform destroy`, then lists anything still tagged with the `preview-id`. It retries with back-off and alerts the owner if anything is left.
5. **Sweep what escaped.** A daily function uses the Resource Groups Tagging API to find resources whose `expires-at` has passed. It deletes them, or reports them if it can't. This catches failed teardowns and anything created outside Terraform.
6. **A budget as the last line.** A monthly budget on the previews account has a budget action at 100%: it attaches an SCP that denies new creates. Existing previews keep running until they expire, and nobody can start a new one until the budget resets or someone raises it.

## Settings that make destroy succeed

Preview modules need different defaults from production ones:

| Resource | Production | Preview |
|---|---|---|
| S3 bucket | `force_destroy = false` | `force_destroy = true` |
| ECR repository | `force_delete = false` | `force_delete = true` |
| RDS or Aurora | final snapshot, deletion protection on | `skip_final_snapshot = true`, deletion protection off |
| Secrets Manager secret | 30-day recovery window | `recovery_window_in_days = 0` |
| Load balancer | deletion protection on | off |
| CloudWatch log groups | created by the service | created in Terraform, so they are tagged and destroyed |

Keep these as module variables with safe production defaults, and set them only in the preview workspace.

## Watch out for

- **Controllers create things Terraform doesn't know about.** The AWS Load Balancer Controller and the EBS CSI driver both create AWS resources. Give them default tags (`--default-tags` and `extraTags`) with the preview ID, and delete their Kubernetes objects before destroying the cluster.
- **Not every create call accepts tags.** An SCP that requires tags will block services whose create call can't take them. Apply the tag rule only to actions you've tested, and let the sweeper handle the rest.
- **Budget data lags.** AWS Budgets updates several times a day, not instantly, so the budget action is a backstop, not a fast brake.
- **Pin the tools.** A destroy run months later with newer provider versions can fail. Pin Terraform and provider versions in the preview workspace.
- **Expired doesn't mean unused.** Warn the owner a few hours before the expiry, with the `/keep` command in the message.
- **The sweeper deletes things.** Start it in report-only mode, and only let it delete resources in the previews account.

## Prove these first

1. **A teardown from a real failure.** Break a destroy on purpose (an attached load balancer, a non-empty bucket) and check that the workflow cleans up or raises an alert.
2. **Tag coverage.** After a full apply, compare everything in the account with what carries `preview-id`. The gap is what the sweeper must handle.
3. **SCP side effects.** Check that the tag rule doesn't break service-linked role creation or controllers.
4. **Concurrency.** Open twenty pull requests at once and check that state locks, quotas and the schedule names don't collide.

## Cost

The machinery costs very little: a schedule per preview, a short Step Functions run, CodeBuild minutes for apply and destroy, and a daily Lambda run. Savings come from previews living for days, not months. Check current [EventBridge Scheduler](https://aws.amazon.com/eventbridge/pricing/) and [Step Functions](https://aws.amazon.com/step-functions/pricing/) pricing.

## Further reading

- [EventBridge Scheduler: one-time schedules](https://docs.aws.amazon.com/scheduler/latest/UserGuide/schedule-types.html)
- [Deleting schedules after they run](https://aws.amazon.com/blogs/compute/automatically-delete-schedules-upon-completion-with-amazon-eventbridge-scheduler/)
- [AWS Budgets actions](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-controls.html)
- [SCP examples for tags](https://docs.aws.amazon.com/organizations/latest/userguide/orgs_manage_policies_scps_examples_tagging.html)
- [Resource Groups Tagging API](https://docs.aws.amazon.com/resourcegroupstagging/latest/APIReference/overview.html)
- [Terraform AWS provider: default tags](https://registry.terraform.io/providers/hashicorp/aws/latest/docs#default_tags-configuration-block)
