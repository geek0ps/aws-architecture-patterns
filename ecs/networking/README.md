# ECS networking

ECS networking decides how tasks get IP addresses, how traffic reaches them, and how services find each other. This guide covers:

1. Network modes
2. Subnets and IP planning
3. Load balancers
4. Service-to-service traffic
5. Private access to AWS services

![ECS networking: users reach an ALB in public subnets through an internet gateway; frontend and backend tasks run in private subnets, each with its own ENI and security group; Service Connect links frontend to backend; backend reaches AWS through VPC endpoints and a payments service in another account through VPC Lattice; NAT gateways handle other egress](diagrams/ecs-networking.drawio.svg)

*Every task gets its own IP and security group. The ALB targets task IPs directly, and services call each other by short name through Service Connect.*

## 1. Network modes

| Mode | What a task gets | Works on | Use it when |
|------|------------------|----------|-------------|
| **awsvpc** | Its own ENI, private IP and security groups | Fargate (required), Managed Instances, EC2 | Almost always. Per-task security groups and VPC Flow Logs per task |
| **bridge** | Docker's virtual network on the host; ports mapped to the host | EC2 only | Many small tasks per instance and you don't need per-task security groups |
| **host** | The host's network stack directly | EC2 only | Very low network latency, one task per port per host |
| **none** | No external network | EC2 | Batch jobs that need no network |

Use `awsvpc` unless you have a reason not to. On EC2, turn on **ENI trunking** so an instance can run more awsvpc tasks than its normal ENI limit.

## 2. Subnets and IP planning

With awsvpc, every task uses one IP from the subnet. Plan for the peak task count during deployments, when old and new tasks run at the same time.

| Subnet tier | Size per AZ | Holds |
|-------------|-------------|-------|
| Public | /24 | Internet-facing ALBs and NLBs, NAT gateways |
| Private | /20 or larger | Tasks, internal load balancers, interface endpoints |

- Run tasks in private subnets with `assignPublicIp` off. Use a NAT gateway per AZ or VPC endpoints for outbound traffic.
- Give each service its own security group. Allow traffic from the load balancer's security group, and from other services' security groups, not from CIDR ranges.

## 3. Load balancers

| Option | Layer | Use it for |
|--------|-------|------------|
| **ALB** | 7 | HTTP, HTTPS and gRPC. Path and host routing, AWS WAF, ACM certificates, OIDC auth |
| **NLB** | 4 | TCP, UDP and TLS, static IPs, PrivateLink endpoint services |
| **No load balancer** | – | Queue workers and internal services reached through Service Connect |

- With awsvpc, use target type `ip`. The load balancer sends traffic to each task's own IP.
- One ALB can front many services through listener rules. You don't need one ALB per service.
- Blue/green, canary and linear deployments use a production listener and a test listener. See [deployment architectures](../deployment-architectures/README.md).

## 4. Service-to-service traffic

| Option | How it works | Use it when |
|--------|-------------|-------------|
| **Service Connect** | ECS adds a managed proxy to each task. Clients call `http://backend:8080`; the proxy load balances, retries and reports metrics to CloudWatch | Recommended for services in the same namespace. No extra load balancer |
| **Service discovery** | Registers task IPs in Cloud Map DNS. Clients resolve DNS and connect directly | Clients that need plain DNS, or non-ECS clients |
| **Internal ALB** | A load balancer between services | Rich L7 routing or WAF between services |
| **Amazon VPC Lattice** | Service network across VPCs and accounts, with IAM auth policies | Services owned by other teams or accounts, mixed ECS, EKS, Lambda and EC2 |

AWS App Mesh reached end of support on 30 September 2026. Move ECS services that used it to Service Connect.

## 5. Private access to AWS services

Tasks in private subnets need a path to ECR, CloudWatch Logs, Secrets Manager and other AWS APIs. Use VPC endpoints instead of sending this traffic through NAT:

- Gateway endpoint: `s3` (ECR image layers come from S3)
- Interface endpoints: `ecr.api`, `ecr.dkr`, `logs`, plus `secretsmanager`, `ssm` and `kms` if you use them
- For ECS Exec: `ssmmessages`
- On EC2 instances: `ecs`, `ecs-agent` and `ecs-telemetry` so the agent can reach ECS

## Approaches compared

Two decisions: how outside traffic reaches your services, and how services call each other.

### Inbound: how clients reach the service

A load balancer suits steady HTTP traffic. API Gateway adds API features and per-request pricing.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. One ALB for many services](#option-a-one-alb-for-many-services) | Most HTTP services. Sharing one ALB across services shares its cost. | An ALB costs money every hour even with no traffic. |
| [B. API Gateway with a VPC link](#option-b-api-gateway-with-a-vpc-link) | You want API features (JWT auth, throttling, usage plans), or traffic is low and spiky. | Per-request pricing gets expensive at high, steady traffic. |

#### Option A: One ALB for many services

![An ALB in public subnets routes by host and path to the web and orders services; task security groups allow only the ALB](diagrams/pattern-alb-routing.drawio.svg)

**How it works.** One internet-facing ALB terminates TLS and sends each request to a service's target group by host or path. Tasks register by IP and their security group allows only the ALB.

**Choose it when.** Most HTTP services. Sharing one ALB across services shares its cost.

**Watch out for**

- An ALB costs money every hour even with no traffic.
- Rule priorities across teams need an owner, or one team's rule shadows another's.

#### Option B: API Gateway with a VPC link

![An HTTP API with a JWT authorizer reaches private ECS services through a VPC link and Cloud Map, with no load balancer](diagrams/pattern-api-gateway-vpc-link.drawio.svg)

**How it works.** An API Gateway HTTP API handles routing, JWT auth and throttling, then reaches private tasks through a VPC link. Routes point at Cloud Map services that ECS keeps up to date, so no load balancer is needed.

**Choose it when.** You want API features (JWT auth, throttling, usage plans), or traffic is low and spiky.

**Watch out for**

- Per-request pricing gets expensive at high, steady traffic.
- HTTP APIs time out after 30 seconds.

### Service to service

Inside one ECS namespace, Service Connect is simplest. Across accounts or compute types, VPC Lattice.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Service Connect](#option-a-service-connect) | Callers and services are ECS services in the same namespace and you want retries, timeouts and metrics with no code. | The proxy uses some CPU and memory in every task; include it in task sizing. |
| [B. VPC Lattice](#option-b-vpc-lattice) | Callers are in other VPCs or accounts, or use other compute. | Charged per service-hour, per GB and per request. |

#### Option A: Service Connect

![frontend, orders and payments services call each other by short name through Service Connect proxies, with discovery in Cloud Map](diagrams/pattern-service-connect.drawio.svg)

**How it works.** Service Connect. Services in one Cloud Map namespace call each other by short name. ECS adds a proxy to each task that balances across healthy tasks, retries failed requests, detects outliers and publishes per-service metrics, so internal load balancers are not needed.

**Choose it when.** Callers and services are ECS services in the same namespace and you want retries, timeouts and metrics with no code.

**Watch out for**

- The proxy uses some CPU and memory in every task; include it in task sizing.
- Service Connect works between ECS services. To reach other compute, or other accounts, use VPC Lattice.

#### Option B: VPC Lattice

![Frontend tasks and a Lambda function in one account call an ECS service in another account by name through a shared Lattice service network](diagrams/pattern-vpc-lattice.drawio.svg)

**How it works.** The ECS service lists a VPC Lattice target group, and ECS registers task IPs in it. Callers in any associated VPC or account, on ECS, EKS, EC2 or Lambda, reach it by DNS name, and auth policies decide who may call.

**Choose it when.** Callers are in other VPCs or accounts, or use other compute.

**Watch out for**

- Charged per service-hour, per GB and per request.
- Task security groups must allow the VPC Lattice prefix list.

### More patterns: real problems and how to solve them

#### Run tasks in private subnets without NAT

![A Fargate task in private subnets reaches ECR, CloudWatch Logs, Secrets Manager and S3 through VPC endpoints, with no NAT](diagrams/pattern-no-nat-endpoints.drawio.svg)

**Problem.** Tasks in private subnets pull images and send logs through NAT gateways. NAT data charges are a large part of the bill, and security wants no internet path at all.

**Solution.** Interface endpoints for ecr.api, ecr.dkr, CloudWatch Logs and Secrets Manager, and a gateway endpoint for S3, where ECR stores image layers. Tasks reach every AWS service they need privately, and the VPC needs no internet gateway or NAT.

**Watch out for**

- Each interface endpoint costs per AZ per hour. With many VPCs, centralise them in a shared VPC.
- Any other AWS service or internet API the app calls needs its own endpoint or a NAT path. To limit that path to approved domains, see [per-pod egress control](../../multi-account/egress-control/README.md).
## Checklist

- [ ] awsvpc mode, tasks in private subnets, no public IPs
- [ ] One security group per service, rules by security group reference
- [ ] Subnets sized for peak task count during deployments
- [ ] ALB target type `ip`, one ALB shared across services
- [ ] Service Connect for service-to-service calls; VPC Lattice across accounts
- [ ] VPC endpoints for ECR, S3 and CloudWatch Logs; NAT gateway per AZ for the rest
