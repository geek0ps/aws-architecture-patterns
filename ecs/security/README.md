# ECS security

ECS security comes down to two IAM roles, one security group per task, secrets that never sit in the task definition, and visibility into what runs. This guide covers:

1. IAM: task execution role and task role
2. Network isolation
3. Secrets
4. Images
5. Shell access with ECS Exec
6. Runtime detection and guardrails

![ECS security: Inspector scans ECR images; the task execution role pulls images, fetches secrets from Secrets Manager and sends logs to CloudWatch; each task runs in its own security group; the task role gives the code access to DynamoDB and S3; engineers open audited shells through ECS Exec and Systems Manager; GuardDuty Runtime Monitoring watches tasks](diagrams/ecs-security.drawio.svg)

## 1. Two IAM roles

| | Task execution role | Task role |
|---|---|---|
| **Used by** | The ECS agent and Fargate, before and around your container | Your application code |
| **Typical permissions** | Pull from ECR, write to CloudWatch Logs, read the secrets named in the task definition | Exactly the AWS resources the app uses: one table, one bucket, one queue |
| **Your code sees it** | No | Yes, as temporary credentials |

- Give each service its own task role. Don't share one broad role across services.
- Add conditions such as `aws:SourceAccount` and `aws:SourceArn` to the role trust policies to prevent confused-deputy use.
- On EC2 instances, block tasks from the instance role: set `ECS_AWSVPC_BLOCK_IMDS` (awsvpc) or block IMDS access with iptables, and require IMDSv2.

## 2. Network isolation

- Use awsvpc mode so each task has its own ENI and **security group**. A database can then allow just one service, not every task on a host.
- Run tasks in private subnets without public IPs.
- Use VPC Lattice auth policies or Service Connect with TLS for service-to-service traffic that crosses trust boundaries.

## 3. Secrets

- Reference secrets in the task definition with `secrets` and a Secrets Manager or Parameter Store ARN. ECS injects them as environment variables when the task starts. The value never appears in the task definition.
- The task execution role needs `secretsmanager:GetSecretValue` (and `kms:Decrypt` for a customer managed key) on those secrets.
- Injected values don't change while the task runs. After rotation, start a new deployment, or have the app read the secret through the SDK.
- Never put secrets in plain `environment` variables or bake them into images.

## 4. Images

- Turn on ECR **enhanced scanning** (Amazon Inspector). It scans on push and again when new CVEs appear.
- Set **tag immutability** and deploy by digest.
- Use ECR pull-through cache for public images so you pull from your own registry.
- In the task definition: run as a non-root `user`, set `readonlyRootFilesystem: true`, don't use `privileged`, and drop Linux capabilities you don't need.

## 5. ECS Exec

ECS Exec opens a shell or runs a command in a running container through Systems Manager Session Manager. No SSH, no open ports.

- Turn it on per service with `enableExecuteCommand`. The task role needs the `ssmmessages` permissions.
- Control who can use it with IAM on `ecs:ExecuteCommand`, scoped by cluster, service tags or container name.
- Log sessions to CloudWatch Logs or S3 and encrypt them with a KMS key. CloudTrail records each `ExecuteCommand` call.

## 6. Runtime detection and guardrails

| Layer | Tool | What it does |
|-------|------|-------------|
| **Runtime** | GuardDuty Runtime Monitoring | Adds an agent to Fargate tasks (as a sidecar) and EC2 hosts and flags threats such as crypto mining and reverse shells. Fargate tasks need a task execution role for the agent to be added |
| **Audit** | CloudTrail | Records ECS API calls, including ECS Exec |
| **Posture** | AWS Security Hub | Checks task definitions and services against ECS best-practice controls |
| **Account** | Service control policies | Stop teams from turning off logging or running privileged containers |

## Patterns: real problems and how this solves them

### Rotate database passwords without redeploying

**Problem.** Database passwords sit in environment variables in task definitions. Rotating one means a redeploy, so nobody rotates them.

**Solution.** RDS manages the master password in Secrets Manager and rotates it. The app reads it at runtime from the Secrets Manager Agent sidecar on localhost, which fetches with the task role and caches it. The secret is encrypted with a customer managed KMS key.

![An app reads its database password from a Secrets Manager Agent sidecar; RDS rotates the secret, KMS encrypts it](diagrams/pattern-secret-rotation.drawio.svg)

**Watch out for**

- Handle the moment of rotation: on a login failure, refresh the secret and retry once.
- Secrets in the task definition are fine for values that never rotate; ECS reads them only at task start.

### Detect a compromised task and contain it

**Problem.** A vulnerable dependency lets an attacker run a crypto miner in a container. Nobody notices for weeks, and when they do, the task and its logs are gone.

**Solution.** GuardDuty Runtime Monitoring adds a managed agent to Fargate tasks and raises findings on suspicious process, file and network activity. An EventBridge rule sends high-severity findings to a Lambda function that records the task's details and stops it, and SNS pages the on-call engineer. FireLens has already shipped the logs to an S3 bucket with Object Lock.

![GuardDuty detects a threat in a Fargate task; EventBridge and Lambda stop the task and page on-call while FireLens keeps logs in S3](diagrams/pattern-runtime-threat-response.drawio.svg)

**Watch out for**

- Stopping the task removes the attacker but not the cause. Patch the image, or the replacement is vulnerable too.
- Start with notify-only and add automatic stops once you trust the findings.
## Checklist

- [ ] Separate task execution role and task role, one task role per service
- [ ] awsvpc with a security group per service; private subnets
- [ ] Secrets injected from Secrets Manager; none in plain environment variables
- [ ] ECR enhanced scanning, immutable tags, deploy by digest
- [ ] Non-root user, read-only root file system, no privileged mode
- [ ] ECS Exec limited by IAM and logged
- [ ] GuardDuty Runtime Monitoring on for ECS
