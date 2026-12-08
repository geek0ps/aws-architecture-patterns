# AWS Lambda

AWS Lambda runs your code without servers to manage. You upload code or a container image, connect it to an event source or an HTTP endpoint, and Lambda runs and scales it. These four guides cover the main decisions.

| Topic | What it covers |
|-------|----------------|
| [Deployment architectures](deployment-architectures/README.md) | Event Functions, Web Functions and MicroVMs; default compute vs Lambda Managed Instances; durable functions; versions, aliases and safe releases; concurrency |
| [Networking](networking/README.md) | The Lambda-owned VPC, attaching to your VPC, Hyperplane ENIs, RDS Proxy, VPC endpoints, function URLs and Web Function endpoints |
| [Storage](storage/README.md) | Deployment packages and layers, `/tmp`, EFS, S3 Files, and calling S3 or DynamoDB |
| [Security](security/README.md) | Resource-based policies and execution roles, code signing, secrets, isolation and tenant isolation mode, GuardDuty Lambda Protection |

## Key limits (December 2026)

| Limit | Value |
|-------|-------|
| Memory | 128 MB to 10,240 MB (CPU scales with memory) |
| Timeout | Up to 30 minutes (1,800 seconds). On Managed Instances, up to 90 minutes for asynchronous and event source mapping invocations |
| `/tmp` | 512 MB to 10,240 MB |
| Payload | 6 MB synchronous request and response, 200 MB streamed response, 1 MB asynchronous |
| Package | 250 MB unzipped (zip plus layers), 10 GB container image, 5 layers |
| Concurrency | 1,000 per Region by default; you can request more |

## Shared responsibility

| AWS runs | You run |
|----------|---------|
| Servers, OS, patching, scaling, availability across AZs | Your code and its dependencies |
| Managed runtimes and their security patches | Runtime version upgrades before a runtime is deprecated |
| Isolation between execution environments | IAM: who may invoke, what the function may call |
| | Configuration: memory, timeout, concurrency, VPC, secrets |

## Cost basics

- Default compute: per request plus per GB-second of duration. Provisioned concurrency and SnapStart restores have their own charges.
- Web Functions: billed on active CPU time, and many requests share one environment.
- Lambda Managed Instances: EC2 instance pricing, with Savings Plans and Reserved Instances, plus a management fee.
- Data transfer, NAT gateways and the services you call bill as usual.
