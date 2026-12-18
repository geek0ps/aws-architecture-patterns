# Catch changes made outside Terraform within minutes

Someone fixes production in the console at 2 a.m. How long until you know, and do you know who did it?

> **Status:** this is a reference design based on AWS documentation as of December 2026. It has not been deployed end to end. [Prove these first](#prove-these-first) lists what to test before you build on it.

![Write API calls in each workload account reach the default event bus through CloudTrail. A rule drops reads and the Terraform roles and forwards the rest to a central bus. A function finds the owning stack, a FIFO queue collapses bursts, and a read-only plan reports the drift to a person](diagrams/console-change-detection.drawio.svg)

## The problem

Infrastructure as code only works if the code is the only way changes happen. In practice people still use the console during incidents, and tools still create things on the side. Then one of two things happens:

- The next `terraform apply` quietly reverts the fix, and the incident comes back.
- A nightly `terraform plan` reports drift many hours later. By then nobody remembers who changed what, or why.

Denying all console writes with a service control policy prevents this, but teams need a way to act in an emergency. Detection is the other half: let the change happen, and make sure a person knows within minutes.

## Options

| Option | How soon you know | Says who made the change | Covers every stack | Gap |
|---|---|---|---|---|
| Nightly `terraform plan` in CI | Hours | No | Yes | Slow, and runs plans that find nothing |
| HCP Terraform drift detection | Hours (scheduled) | No | Only workspaces in HCP Terraform | Same as above |
| AWS Config rules | Minutes | Yes | Only what a rule checks | You write a rule for each setting; it doesn't know Terraform's intent |
| CloudFormation drift detection | On demand | No | CloudFormation stacks only | Not for Terraform |
| **CloudTrail events start a targeted plan** | Minutes | Yes | Yes | You build the glue, and the limits below |

**Choose this design when** you run many Terraform stacks across accounts and want to hear about manual changes while the person who made them is still around. Keep the nightly plan too: it catches what events miss.

## How it works

1. **Every write is already an event.** With a CloudTrail trail logging management events, write API calls arrive on each account's default EventBridge bus as `AWS API Call via CloudTrail`. Nothing to install in the workload.
2. **Drop the noise in the account.** A rule on the default bus forwards only changes made by people. With the normal `ENABLED` state a rule skips read-only events; the pattern also excludes the Terraform deploy roles and AWS service-linked roles by `sessionIssuer.arn`. Matching events go to a central bus in a tooling account.
3. **Find the stack that owns the resource.** A function reads the resource ARN or ID from the event. If the resource has a `tf-stack` tag, that names the stack. If not, it looks the ID up in a state index: a small DynamoDB table that another function rebuilds whenever a state file in the state bucket changes.
4. **One plan per stack, not per click.** The function sends one message to a FIFO queue with the stack name as the message deduplication ID. SQS drops duplicates with the same ID for five minutes, so twenty console clicks in a row start one plan.
5. **Plan, never apply.** CodeBuild runs `terraform plan -refresh-only -detailed-exitcode` for that stack, using a read-only role in the target account. Exit code `2` means real resources no longer match the state.
6. **Tell a person, with context.** The alert names who made the change (from `userIdentity`), whether it came from the console (`sessionCredentialFromConsole`), the source IP, the stack, and a short summary of the drift. The person then keeps it (updates the code in a pull request) or reverts it (runs apply).

## The rule in each account

```json
{
  "detail-type": ["AWS API Call via CloudTrail"],
  "detail": {
    "readOnly": [false],
    "userIdentity": {
      "sessionContext": {
        "sessionIssuer": {
          "arn": [{ "anything-but": { "wildcard": [
            "arn:aws:iam::*:role/terraform-deploy-*",
            "arn:aws:iam::*:role/aws-service-role/*"
          ] } }]
        }
      }
    }
  }
}
```

The role names are examples; match yours. Check the pattern against real events with `aws events test-event-pattern` before you rely on it.

## Five things that slip past, and what catches them

| What happens | What catches it |
|---|---|
| A resource is created by hand and never added to Terraform | No stack owns it. Alert on "created, no `tf-stack` tag and not in the state index" instead of planning |
| A controller in a cluster creates load balancers or volumes | These come from service roles you excluded. Tag them from the controller and leave them out of drift |
| The change is in IAM, CloudFront or another global service | Those calls are logged in `us-east-1`. Add the rule there as well as in your home Region |
| The event never arrives | EventBridge delivery from CloudTrail is best effort. Keep the nightly plan as a backstop |
| Someone edits the state file itself | S3 data events on the state bucket, and a bucket policy that only the pipeline can write |

## Watch out for

- **Plans can contain secrets.** Never post the full plan to chat. Send a summary (resource address and changed attribute names) and link to the CodeBuild log, which only the platform team can read.
- **The read-only role needs to read everything in the stack.** A refresh calls `Describe` and `Get` on every resource. `ReadOnlyAccess` plus decrypt on the stack's KMS keys usually covers it.
- **Refresh-only shows drift, not intent.** It tells you a value changed. Whether the change was right is a human decision, so don't auto-revert, except for a short list such as security group rules open to `0.0.0.0/0`.
- **Locks.** A plan that runs while the pipeline is applying will wait for or fail on the state lock. Use `-lock-timeout` and retry once.
- **Cost of noisy accounts.** Busy accounts send many write events. The filter in the account keeps cross-account traffic, and the charges for it, small.
- **Exclude by role, not by user agent.** User agents are set by the client and are easy to fake. Session issuer ARNs are not.
- **Pair it with prevention.** An SCP that denies writes in production except from the pipeline roles and an emergency role (see [break-glass access](../break-glass-access/README.md)) leaves this design to catch the emergencies.

## Prove these first

1. **Delay.** Measure the time from a console change to the alert, across several services. CloudTrail usually delivers within minutes, but it is not guaranteed.
2. **Event shapes.** Check that the resource identifier is where you expect for the services you use most. Some events put it in `requestParameters`, some in `responseElements`, some nowhere useful.
3. **The state index.** Check that it can cover your largest state files, and that it updates within a minute of an apply.
4. **Filter accuracy.** Run in report-only mode for two weeks and count the false alarms before you page anyone.

## Cost

Small for most organizations. The main parts are EventBridge cross-account delivery (charged per event), Lambda and DynamoDB at low volume, and CodeBuild minutes for each plan. A team making ten manual changes a day runs ten short plans. Check current [EventBridge](https://aws.amazon.com/eventbridge/pricing/) and [CodeBuild](https://aws.amazon.com/codebuild/pricing/) pricing.

## Further reading

- [Receiving events from AWS services through CloudTrail](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-service-event-cloudtrail.html)
- [Read-only management events in EventBridge](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-service-event-cloudtrail-management.html)
- [Content filtering in event patterns](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-create-pattern-operators.html)
- [Exactly-once processing in SQS FIFO queues](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/FIFO-queues-exactly-once-processing.html)
- [Terraform: refresh-only mode](https://developer.hashicorp.com/terraform/tutorials/state/refresh)
