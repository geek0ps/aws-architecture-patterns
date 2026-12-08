# Lambda security

Lambda security is mostly IAM: who may invoke the function, and what the function may call. Around that sit code integrity, secrets, isolation and threat detection. This guide covers:

1. Invoke permissions: resource-based policies and front-door auth
2. The execution role
3. Code signing
4. Secrets and encryption
5. Isolation and tenant isolation mode
6. Detection and guardrails

![Lambda security: clients reach API Gateway with an authorizer and AWS WAF; S3 events invoke the function through a resource-based policy; CI builds a zip that AWS Signer signs before deploy; the function assumes an execution role scoped to one DynamoDB table; the Parameters and Secrets extension reads Secrets Manager, encrypted with KMS; GuardDuty Lambda Protection monitors the function](diagrams/lambda-security.drawio.svg)

## 1. Who may invoke the function

- A **resource-based policy** on the function lists the principals allowed to invoke it. When you add an S3, SNS or EventBridge trigger, add `aws:SourceAccount` and `aws:SourceArn` conditions so another account's resource can't invoke it.
- **API Gateway** checks callers with IAM, Cognito or a Lambda authorizer. Put **AWS WAF** in front of public APIs.
- **Function URLs** use `AWS_IAM` or `NONE`. With `NONE`, the function itself must check every request. New function URLs need both `lambda:InvokeFunctionUrl` and `lambda:InvokeFunction`.
- **Web Functions** use `IamAuth` or `ApplicationManaged` (your code handles auth).

## 2. The execution role

The function gets temporary credentials for its execution role on every invocation.

- One role per function, scoped to the exact actions and resource ARNs it uses.
- Use IAM Access Analyzer to generate a policy from CloudTrail activity and remove unused permissions.
- Event source mappings (SQS, Kinesis, DynamoDB Streams) use the execution role to read from the source, so it needs those read permissions too.

## 3. Code signing

A **code signing config** makes Lambda accept only code signed by an allowed **AWS Signer** profile.

- Sign the zip in CI after the build.
- Set the policy to `Enforce` so unsigned or tampered code is rejected at deploy.
- For container images, sign images in ECR and verify them in the pipeline.

## 4. Secrets and encryption

- Lambda encrypts environment variables at rest with KMS. Use a customer managed key if you need control over the key policy.
- Don't put secrets in environment variables. Fetch them from **Secrets Manager** or **Parameter Store**.
- The **AWS Parameters and Secrets Lambda Extension** fetches and caches values over a local HTTP endpoint, which cuts latency and API calls.

## 5. Isolation

- Each execution environment runs in its own **Firecracker microVM**. Environments are never shared between functions or accounts.
- Warm environments are reused for later invocations of the same function. Don't leave one caller's data in memory or `/tmp` where the next caller could see it.
- **Tenant isolation mode** keeps a separate set of environments for each tenant ID you pass on invoke. Use it for multi-tenant SaaS where tenants must not share an environment.
- To run untrusted or AI-generated code, use a **Lambda MicroVM** as a sandbox instead of running it inside your function.

## 6. Detection and guardrails

| Layer | Tool | What it does |
|-------|------|-------------|
| **Runtime** | GuardDuty Lambda Protection | Watches network activity from functions and flags calls to known malicious hosts, such as crypto-mining pools |
| **Code** | Amazon Inspector | Scans function packages and layers for vulnerable dependencies and code issues |
| **Audit** | CloudTrail | Records management calls such as `UpdateFunctionCode` and `AddPermission` |
| **Posture** | AWS Security Hub | Flags public function policies, deprecated runtimes and missing VPC config |
| **Account** | Service control policies | Stop function URLs with `NONE` auth or deployments without code signing |

## Approaches compared

Two decisions: how the function gets its secrets, and how the API decides who may call it.

### Secrets: how values reach the function

Environment variables are simple but visible to anyone who can read the configuration. The extension fetches and caches at run time.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Environment variables encrypted with KMS](#option-a-environment-variables-encrypted-with-kms) | Low-risk configuration, or a value that never rotates and few people can read. | Anyone with lambda:GetFunctionConfiguration (and decrypt on the key) sees the value. |
| [B. Parameters and Secrets Lambda extension](#option-b-parameters-and-secrets-lambda-extension) | Functions read secrets on most invocations and you want fewer API calls and no SDK dependency. | After a rotation, the old value can be served until the TTL expires; retry once on a login failure. |

#### Option A: Environment variables encrypted with KMS

![A pipeline sets an env var, Lambda encrypts it at rest with a customer managed key, and anyone who can read the configuration sees it in plain text](diagrams/pattern-env-vars-kms.drawio.svg)

**How it works.** The value is set at deploy time and stored encrypted with a KMS key. The runtime decrypts it before the handler runs.

**Choose it when.** Low-risk configuration, or a value that never rotates and few people can read.

**Watch out for**

- Anyone with lambda:GetFunctionConfiguration (and decrypt on the key) sees the value.
- Rotation means a redeploy, and values tend to leak into templates and logs.

#### Option B: Parameters and Secrets Lambda extension

![The function asks the extension on localhost; the extension caches values and fetches from Secrets Manager or Parameter Store with the execution role](diagrams/pattern-secrets-extension.drawio.svg)

**How it works.** The AWS Parameters and Secrets Lambda Extension runs as a layer and serves secrets and parameters from localhost, caching them for up to 300 seconds. On a miss it fetches with the execution role.

**Choose it when.** Functions read secrets on most invocations and you want fewer API calls and no SDK dependency.

**Watch out for**

- After a rotation, the old value can be served until the TTL expires; retry once on a login failure.
- The extension adds a little to cold-start time.

### API auth: who may call the function

Let API Gateway reject bad requests before your function runs.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Cognito JWT authorizer](#option-a-cognito-jwt-authorizer) | End users sign in with Cognito or another OIDC provider. | Only standard JWTs; custom tokens or API keys need a Lambda authorizer. |
| [B. Lambda authorizer](#option-b-lambda-authorizer) | Callers use API keys, HMAC signatures or a legacy token format, or the decision needs a lookup. | Every uncached request runs an extra function; tune the cache TTL. |

#### Option A: Cognito JWT authorizer

![A user signs in to Cognito, sends the token to an HTTP API, and the JWT authorizer rejects bad tokens before the function runs; the function scopes data by user](diagrams/pattern-jwt-authorizer.drawio.svg)

**How it works.** An HTTP API JWT authorizer checks the token's signature, issuer, audience, expiry and scopes before the function runs. The function gets verified claims and scopes data by the user's ID.

**Choose it when.** End users sign in with Cognito or another OIDC provider.

**Watch out for**

- Only standard JWTs; custom tokens or API keys need a Lambda authorizer.
- Authorization inside the data (which items a user may see) is still your code's job.

#### Option B: Lambda authorizer

![A partner calls API Gateway; an authorizer function checks a hashed key in DynamoDB or an HMAC signature, and passes the tenant to the backend in context](diagrams/pattern-lambda-authorizer.drawio.svg)

**How it works.** API Gateway calls your authorizer function with the token or request headers. It validates keys or signatures however you need, returns allow or deny, and passes context such as the tenant ID to the backend. Results are cached.

**Choose it when.** Callers use API keys, HMAC signatures or a legacy token format, or the decision needs a lookup.

**Watch out for**

- Every uncached request runs an extra function; tune the cache TTL.
- Bugs in the authorizer are security bugs; test them like it.

### More patterns: real problems and how to solve them

#### Keep SaaS tenants apart in one function

![API Gateway passes the tenant ID to a function in tenant isolation mode; each tenant gets its own environments and tenant-scoped DynamoDB access](diagrams/pattern-tenant-isolation.drawio.svg)

**Problem.** A SaaS app runs every tenant in the same function. Cached data or a query bug could leak one tenant's data to another, but a function per tenant does not scale.

**Solution.** Lambda tenant isolation mode. API Gateway passes the tenant_id claim from the Cognito token in the X-Amz-Tenant-Id header, and Lambda reuses an execution environment only for the same tenant. The function assumes a role with a tenant session tag, and an IAM condition on the DynamoDB partition key limits each tenant to its own items.

**Watch out for**

- Tenant isolation is set when you create the function and means more cold starts, since environments are not shared across tenants.
- Isolated compute does not replace data isolation; keep the IAM condition.

#### Protect a public webhook endpoint

![WAF and API Gateway front a receiver that verifies HMAC signatures and queues events in SQS for a processor that dedupes in DynamoDB](diagrams/pattern-secure-webhook.drawio.svg)

**Problem.** A public webhook URL accepts any POST. Attackers can forge or flood events, and slow processing makes the sender time out and retry.

**Solution.** AWS WAF allows only the sender's IP ranges and rate-limits. A small receiver function checks the HMAC signature and timestamp with a secret from Secrets Manager, queues valid events in SQS and returns 200 at once. A processor function does the real work and records event IDs so retries are ignored. Code signing ensures only signed code runs.

**Watch out for**

- Sender IP ranges change; automate the WAF IP set from the sender's published list.
- Rotate the signing secret with the sender, accepting both secrets during the switch.
## Checklist

- [ ] Resource-based policies with source account and source ARN conditions
- [ ] One least-privilege execution role per function
- [ ] Code signing config set to `Enforce` in production
- [ ] Secrets in Secrets Manager through the extension; customer managed KMS key where needed
- [ ] Tenant isolation mode for multi-tenant functions; MicroVMs for untrusted code
- [ ] GuardDuty Lambda Protection and Inspector Lambda scanning on
- [ ] Runtimes on a supported version
