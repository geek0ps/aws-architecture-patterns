# Lambda networking

Lambda networking has two sides: how requests reach a function, and what the function can reach. This guide covers:

1. Front doors: API Gateway, function URLs, Web Function endpoints and event sources
2. The Lambda-owned VPC and attaching to your VPC
3. Databases: RDS Proxy
4. Reaching AWS services and the internet from a VPC

![Lambda networking: clients call API Gateway, which invokes a function running in the Lambda service VPC; VPC config connects it through shared Hyperplane ENIs in two private subnets; one path leads through RDS Proxy to Aurora, another to interface endpoints and a NAT gateway for internet egress](diagrams/lambda-networking.drawio.svg)

## 1. Front doors

| Option | Auth | Use it for |
|--------|------|------------|
| **API Gateway** (REST or HTTP API) | IAM, Cognito, Lambda authorizers, API keys | Public APIs that need throttling, usage plans, request validation or AWS WAF |
| **Function URL** | `AWS_IAM` or `NONE` | A simple HTTPS endpoint for one function: webhooks, internal tools, CloudFront origins |
| **Web Function endpoint** | `IamAuth` or `ApplicationManaged` | HTTP servers running as Web Functions. HomeRegion, MultiRegion or PerRegion endpoints |
| **ALB** | ALB rules, OIDC | Lambda alongside containers behind one load balancer |
| **Event sources** | IAM | SQS, Kinesis, DynamoDB Streams, Kafka, EventBridge, S3 |

Since October 2025, new function URLs need both `lambda:InvokeFunctionUrl` and `lambda:InvokeFunction` permissions on the caller.

## 2. The Lambda-owned VPC

Every function runs in a VPC that Lambda owns. Without VPC config it can reach the internet and public AWS endpoints, but not resources in your private subnets.

Add **VPC config** (subnets and security groups) to reach private resources such as RDS, ElastiCache or internal APIs.

- Lambda creates **Hyperplane ENIs** in your subnets. One ENI is shared by every function that uses the same subnet and security group combination, so scaling does not use more IP addresses.
- Creating a new ENI takes time when you first attach a function or change its network config. Invocations themselves don't create ENIs.
- Choose subnets in at least two AZs.
- Use security groups as the allow list. The database security group should allow the function's security group.

**Web Functions** reach a VPC differently: through an egress network connector, available for HomeRegion endpoints only. Their endpoints are not reachable through PrivateLink.

## 3. Databases: RDS Proxy

Lambda can scale to hundreds of concurrent environments in seconds. Each one opening its own database connection can exhaust a relational database.

- **RDS Proxy** pools and shares connections, and fails over to a standby faster than a direct connection.
- Authenticate to the proxy with IAM, and keep database credentials in Secrets Manager.
- For DynamoDB and other HTTP-based services, connection pooling is not a problem.

## 4. Reaching AWS services and the internet

A function attached to a VPC has no public IP, even in a public subnet.

| Destination | Path |
|-------------|------|
| S3, DynamoDB | Gateway endpoints (free) |
| Other AWS APIs (Secrets Manager, SQS, KMS, STS) | Interface endpoints |
| The internet | NAT gateway in a public subnet, one per AZ |

Without a NAT gateway or a VPC endpoint, a VPC function cannot reach AWS APIs at all. This is the most common Lambda networking mistake.

## When to attach to a VPC

- **Attach** when the function must reach private resources.
- **Don't attach** when it only calls public AWS APIs and the internet. You avoid NAT costs and ENI setup.

## Patterns: real problems and how this solves them

### Connect Lambda to a relational database at scale

**Problem.** A traffic spike scales Lambda to hundreds of environments. Each opens its own connection, the database hits max_connections, and requests fail.

**Solution.** Put RDS Proxy between the function and Aurora. Functions connect with IAM authentication, the proxy multiplexes their connections onto a small pool, a read-only endpoint sends reads to replicas, and the proxy reads database credentials from Secrets Manager.

![A Lambda function in private subnets connects through RDS Proxy to an Aurora writer and replica; the proxy reads credentials from Secrets Manager](diagrams/pattern-rds-proxy.drawio.svg)

**Watch out for**

- The proxy adds a little latency and costs per vCPU of the database.
- Long transactions and session state pin connections and reduce the pooling benefit.

### An internal API the internet cannot reach

**Problem.** An internal API must be reachable from the corporate network and VPCs, never from the internet, and the team does not want to run servers or load balancers.

**Solution.** A private REST API in API Gateway, reached only through an execute-api interface endpoint. Corporate traffic arrives over Direct Connect or VPN, a Route 53 Resolver inbound endpoint answers DNS from on premises, and the API's resource policy allows calls only from that endpoint.

![Corporate traffic reaches a private API Gateway API over Direct Connect through an execute-api endpoint; Lambda behind it calls DynamoDB](diagrams/pattern-private-api.drawio.svg)

**Watch out for**

- Private APIs are REST APIs only; HTTP APIs cannot be private.
- Every client network needs a route and DNS to the endpoint, so plan this with the network team.
## Checklist

- [ ] API Gateway or a function URL with `AWS_IAM` for each public entry point; WAF on public APIs
- [ ] VPC config only on functions that need private resources
- [ ] Subnets in at least two AZs; one security group per function role
- [ ] RDS Proxy in front of relational databases
- [ ] Gateway endpoints for S3 and DynamoDB; interface endpoints or NAT for other AWS APIs
