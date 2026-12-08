# Amazon ECS

Amazon Elastic Container Service (ECS) is AWS's own container orchestrator. There is no control plane to run or upgrade and no charge for the cluster itself. You define tasks and services; ECS places them on Fargate, on ECS Managed Instances or on EC2 instances you run. These four guides cover the main decisions.

| Topic | What it covers |
|-------|----------------|
| [Deployment architectures](deployment-architectures/README.md) | Launch types and capacity providers (Fargate, Fargate Spot, Managed Instances, EC2), Express Mode, blue/green, canary and linear deployments, multi-AZ and multi-Region |
| [Networking](networking/README.md) | Network modes, awsvpc task ENIs, load balancers, Service Connect, service discovery, VPC Lattice, VPC endpoints |
| [Storage](storage/README.md) | Fargate ephemeral storage, EBS per task, EFS, FSx for Windows File Server, S3 Files, bind mounts and Docker volumes |
| [Security](security/README.md) | Task execution role vs task role, security groups per task, secrets, ECS Exec, image scanning, GuardDuty Runtime Monitoring |

## ECS or EKS

| | ECS | EKS |
|---|---|---|
| **Control plane** | Built in, free, nothing to upgrade | Managed Kubernetes, $0.10 per cluster-hour, upgrade every version |
| **API** | AWS API, CloudFormation, CDK, Terraform | Kubernetes API and its ecosystem (Helm, operators, GitOps) |
| **Portability** | AWS only | Same tools on any Kubernetes |
| **Learning curve** | Small: tasks, services, clusters | Large: Kubernetes plus AWS integration |
| **Good for** | Teams that want containers on AWS with the least to run | Teams that already use Kubernetes or need its ecosystem |

## Shared responsibility

| AWS runs | You run |
|----------|---------|
| The orchestrator, scheduler and APIs | Task definitions, services and scaling policies |
| With Fargate: the hosts, OS and runtime | Container images and their patches |
| With Managed Instances: instance patching and replacement | IAM roles, security groups, secrets |
| | With EC2 launch type: the instances, AMIs and ECS agent |

## Cost basics

- No charge for ECS itself. You pay for compute (Fargate per vCPU and GB per second, or EC2), load balancers, NAT gateways, storage and data transfer.
- Fargate Spot is up to 70% cheaper than Fargate and can be interrupted with a two-minute warning.
- ECS Managed Instances bill the EC2 price plus a management fee per instance.
- Graviton (ARM64) tasks cost less than x86 on both Fargate and EC2.
