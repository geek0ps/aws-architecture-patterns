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

## Approaches compared

The main decision is how callers reach the function. The patterns after it cover how the function reaches private resources.

### Front door: how callers reach the function

Public, private and cross-account callers each have a natural front door.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. CloudFront in front of a function URL](#option-a-cloudfront-in-front-of-a-function-url) | One function serves an API or web app and you want a cheap front door with WAF and a custom domain. | For PUT and POST, clients must send a payload hash header. |
| [B. Private API Gateway](#option-b-private-api-gateway) | Only callers in your VPCs or connected networks may reach the API. | Private APIs are REST APIs only; HTTP APIs cannot be private. |
| [C. Lambda behind VPC Lattice](#option-c-lambda-behind-vpc-lattice) | Containers or instances elsewhere must call a function privately, and you already use Lattice. | Lattice charges per service-hour, per GB and per request. |

#### Option A: CloudFront in front of a function URL

![CloudFront serves the site from S3 and signs /api requests to a function URL with origin access control; direct calls to the URL get 403](diagrams/pattern-cloudfront-function-url.drawio.svg)

**How it works.** CloudFront serves the site from S3 and sends /api requests to a function URL with origin access control, which signs them with SigV4. The function's resource policy allows only that distribution.

**Choose it when.** One function serves an API or web app and you want a cheap front door with WAF and a custom domain.

**Watch out for**

- For PUT and POST, clients must send a payload hash header.
- No API Gateway features such as usage plans or request validation.

#### Option B: Private API Gateway

![Corporate traffic reaches a private API Gateway API over Direct Connect through an execute-api endpoint; Lambda behind it calls DynamoDB](diagrams/pattern-private-api.drawio.svg)

**How it works.** A private REST API in API Gateway, reached only through an execute-api interface endpoint. Corporate traffic arrives over Direct Connect or VPN, a Route 53 Resolver inbound endpoint answers DNS from on premises, and the API's resource policy allows calls only from that endpoint.

**Choose it when.** Only callers in your VPCs or connected networks may reach the API.

**Watch out for**

- Private APIs are REST APIs only; HTTP APIs cannot be private.
- Every client network needs a route and DNS to the endpoint, so plan this with the network team.

#### Option C: Lambda behind VPC Lattice

![EKS pods and an EC2 app in one account call a pricing function in another account through a shared Lattice service network with an auth policy](diagrams/pattern-vpc-lattice.drawio.svg)

**How it works.** A VPC Lattice service with a Lambda target group lets callers in other VPCs and accounts invoke the function over HTTP by name. Auth policies decide who may call; the function needs no VPC config.

**Choose it when.** Containers or instances elsewhere must call a function privately, and you already use Lattice.

**Watch out for**

- Lattice charges per service-hour, per GB and per request.
- Callers must sign requests with SigV4 when the auth policy requires IAM.

### More patterns: real problems and how to solve them

#### Lambda in a VPC with endpoints

![A function with VPC config reaches Aurora through Hyperplane ENIs, AWS services through gateway and interface endpoints, and the internet only through NAT](diagrams/pattern-vpc-access.drawio.svg)

**How it works.** The function is attached to private subnets and a security group. Lambda creates shared Hyperplane ENIs, so it can reach databases and internal services; endpoints reach AWS services, and only internet traffic needs NAT.

**Use it when.** The function must reach private resources such as RDS, ElastiCache or internal services.

**Watch out for**

- A function in a VPC has no internet access until you add NAT or endpoints.
- Do not attach functions that only call AWS APIs; it adds cost and complexity for nothing.

#### Connect Lambda to a relational database at scale

![A Lambda function in private subnets connects through RDS Proxy to an Aurora writer and replica; the proxy reads credentials from Secrets Manager](diagrams/pattern-rds-proxy.drawio.svg)

**Problem.** A traffic spike scales Lambda to hundreds of environments. Each opens its own connection, the database hits max_connections, and requests fail.

**Solution.** Put RDS Proxy between the function and Aurora. Functions connect with IAM authentication, the proxy multiplexes their connections onto a small pool, a read-only endpoint sends reads to replicas, and the proxy reads database credentials from Secrets Manager.

**Watch out for**

- The proxy adds a little latency and costs per vCPU of the database.
- Long transactions and session state pin connections and reduce the pooling benefit.
## Checklist

- [ ] API Gateway or a function URL with `AWS_IAM` for each public entry point; WAF on public APIs
- [ ] VPC config only on functions that need private resources
- [ ] Subnets in at least two AZs; one security group per function role
- [ ] RDS Proxy in front of relational databases
- [ ] Gateway endpoints for S3 and DynamoDB; interface endpoints or NAT for other AWS APIs
