# Emergency access to production with no standing admins

Nobody has admin in production day to day. It's 3 a.m. and something is on fire. How does the on-call engineer get in, and how do you know they did?

> **Status:** this is a reference design based on AWS documentation as of December 2026. It has not been deployed end to end. [Prove these first](#prove-these-first) lists what to test before you build on it.

![Three ways into a production account. Everyday: an on-call engineer requests access, an approver accepts, and IAM Identity Center grants a one-hour IncidentAdmin assignment. If Identity Center is down, two IAM users in a break-glass account with security keys assume a BreakGlass role. For root-only tasks, the management account uses centralized root access and sts:AssumeRoot. Every use is sent to a security account that pages the team, records activity in CloudTrail Lake and can revoke sessions](diagrams/break-glass-access.drawio.svg)

## The problem

Taking standing admin access away from people is right. It also creates new failure modes:

- during an incident, someone finds an old admin access key "kept for emergencies" and uses it;
- the identity provider is the thing that is down, so nobody can sign in at all;
- a root password for a member account is in someone's password manager, unused and unaudited for years;
- access granted "for an hour" is removed, but the session that was already open keeps working for the rest of the day.

Emergency access needs to be designed, limited and tested like any other production path.

## Options

| Option | Works when the IdP is down | Time-limited | Approved by a second person | Gap |
|---|---|---|---|---|
| Standing admin permission set | No | No | No | Everyone is an admin all the time |
| Shared admin IAM user | Yes | No | No | Long-lived keys, no idea who used them |
| Just-in-time access only | No | Yes | Yes | No way in if Identity Center or the IdP fails |
| Break-glass IAM users only | Yes | Partly | Through split custody | Too heavy for everyday incidents |
| **Three layers: just-in-time, break-glass, centralized root** | Yes | Yes | Yes | You run and test all three |

**Choose this design when** you use AWS Organizations with IAM Identity Center and want no standing admin access in production.

## How it works

1. **Everyday: ask, approve, expire.** The on-call engineer asks for an `IncidentAdmin` permission set in one account, for up to an hour, with a reason. A second person approves, and the tool creates a temporary account assignment in IAM Identity Center and removes it when the time is up. [TEAM](https://github.com/aws-samples/iam-identity-center-team) is an open-source AWS sample for this; AWS also lists validated partner tools.
2. **Ending access really ends it.** Removing an assignment stops new sign-ins, but sessions already open keep working until they expire, which can be up to 12 hours. Keep the `IncidentAdmin` session duration at one hour. To end access at once, add a deny to the permission set for sessions issued before now (an `aws:TokenIssueTime` condition), as the Identity Center guide describes.
3. **When Identity Center is down.** A dedicated break-glass account holds two IAM users. Each has a password kept in a safe and a FIDO security key held by a different person, so using one needs two people. Their only permission is `sts:AssumeRole` into a `BreakGlass` role in each account. Those roles trust only the break-glass account and require MFA. If you'd rather not depend on IAM users, the Identity Center guide also describes direct SAML federation from your IdP to each account for this case.
4. **Root without root passwords.** Turn on centralized root access in Organizations and delete root credentials from member accounts. The few tasks that need root, such as unlocking a bucket policy that denies everyone, use `sts:AssumeRoot` from the management account or a delegated admin account. Each session is scoped to one task policy and lasts at most 15 minutes.
5. **Every use is loud.** An EventBridge rule in every account sends `AssumeRole` calls for the `BreakGlass` role, sign-ins by the break-glass users and `AssumeRoot` sessions to a security account. It pages the security team with who, where and the reason. CloudTrail Lake keeps what the session did.

## The BreakGlass role's trust policy

```json
{
  "Effect": "Allow",
  "Principal": { "AWS": "arn:aws:iam::<break-glass-account-id>:root" },
  "Action": "sts:AssumeRole",
  "Condition": {
    "Bool": { "aws:MultiFactorAuthPresent": "true" },
    "ArnLike": { "aws:PrincipalArn": "arn:aws:iam::<break-glass-account-id>:user/breakglass-*" }
  }
}
```

Leave the `BreakGlass` role out of the deny statements in your SCPs with an `aws:PrincipalArn` condition, or SCPs will block it in exactly the situation it exists for.

## Watch out for

- **Test all three paths every quarter.** Break-glass access that has never been used is assumed to work, and usually doesn't: an expired password, a lost key, a changed SCP. Record each test.
- **Sign-in events may be logged in another Region.** Console sign-in events for IAM users can be recorded in `us-east-1`. Put the alert rule there as well as in your home Region.
- **The approver can't be the requester.** Tools allow self-approval if you configure it. Don't, except perhaps for a documented single-person on-call setup.
- **Keep the break-glass account empty.** No workloads, no other users, and an SCP that denies everything except IAM sign-in and `sts:AssumeRole`.
- **TEAM is a sample, not a service.** You deploy and patch it yourself. If that's not acceptable, use a partner tool from the Identity Center validated list.
- **Identity Center lives in one Region.** If that Region has a problem, layer 3 is your way in. That's why it must not depend on Identity Center.
- **Rotate after use.** After any break-glass use, change the password, review the session in CloudTrail Lake and write down why it was needed.

## Prove these first

1. **Revocation.** Grant a one-hour assignment, open a session, remove the assignment and apply the deny. Measure how long the session keeps working.
2. **The alert path.** Use each path in a test account and time how long until security is paged.
3. **SCP exceptions.** Check that the `BreakGlass` role can do what an incident needs under your real SCPs, and that nothing else can use the exception.
4. **Root tasks.** Run each root task you might need (for example `S3UnlockBucketPolicy`) with `sts:AssumeRoot` in a test account.

## Cost

Almost nothing. IAM Identity Center and centralized root access have no charge. TEAM runs on serverless services at low cost. CloudTrail Lake is charged per GB stored and scanned; keep only the management events you need. Check current [CloudTrail](https://aws.amazon.com/cloudtrail/pricing/) pricing.

## Further reading

- [Temporary elevated access in IAM Identity Center](https://docs.aws.amazon.com/singlesignon/latest/userguide/temporary-elevated-access.html)
- [Set up emergency access to the AWS Management Console](https://docs.aws.amazon.com/singlesignon/latest/userguide/emergency-access.html)
- [Use a deny policy to revoke active user permissions](https://docs.aws.amazon.com/singlesignon/latest/userguide/permproperties.html)
- [Centrally manage root access for member accounts](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_root-enable-root-access.html)
- [Well-Architected SEC10-BP05: pre-provision access](https://docs.aws.amazon.com/wellarchitected/latest/security-pillar/sec_incident_response_pre_provision_access.html)
- [Temporary elevated access management (TEAM)](https://aws.amazon.com/blogs/security/temporary-elevated-access-management-with-iam-identity-center/)
