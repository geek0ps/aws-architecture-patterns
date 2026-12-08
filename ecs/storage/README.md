# ECS storage

Containers are temporary. Data that must outlive a task needs a volume backed by an AWS storage service, declared in the task definition. This guide explains what each option is for.

![ECS storage: one EBS volume per task created at launch; EFS shared by many tasks through access points; FSx for Windows File Server for Windows tasks on EC2; Fargate ephemeral storage from 20 to 200 GiB; S3 Files mounting a bucket into a task](diagrams/ecs-storage.drawio.svg)

## The options

| | Fargate ephemeral | Amazon EBS | Amazon EFS | FSx for Windows File Server | Amazon S3 Files | Bind mount / Docker volume |
|---|---|---|---|---|---|---|
| **Type** | Task-local disk | Block, one volume per task | Shared file system (NFS) | Shared file system (SMB) | S3 bucket as a file system | Host disk |
| **Lifetime** | Ends with the task | Deleted when the task stops, unless you keep it | Persistent | Persistent | Persistent, synced with S3 | Ends with the host |
| **Shared between tasks** | No | No | Yes, across AZs | Yes | Yes | Only on the same host |
| **Fargate** | Yes | Yes | Yes | No | Yes | Bind mounts only |
| **Managed Instances / EC2** | – | Yes | Yes | EC2 Windows only | Yes | Yes (Docker volumes EC2 only) |
| **Size** | 20 GiB default, up to 200 GiB | Up to the EBS volume limit | Grows automatically | Provisioned | Bucket size | Instance disk |
| **Typical use** | Scratch space, large images, temp files | Databases, data processing that needs fast local disk | Shared content, uploads, CMS, ML notebooks | Windows apps that need SMB shares | File-based tools working on S3 data | Sharing files between containers in one task |

## Fargate ephemeral storage

Every Fargate task gets 20 GiB of ephemeral storage, encrypted by default. Raise it up to 200 GiB with `ephemeralStorage` in the task definition. Use it for scratch data only.

## Amazon EBS per task

ECS can create and attach one EBS volume to each task when it starts.

- Mark the volume `configuredAtLaunch` in the task definition and give the size, type and an optional snapshot in the service or `RunTask` call.
- One volume per task. It lives in the task's AZ.
- By default ECS deletes the volume when the task stops. Change the termination policy to keep it.
- Start from a snapshot to give each task a copy of a prepared dataset.
- Works on Fargate, ECS Managed Instances and EC2.

EBS is not shared storage. A task that replaces a failed one gets a new volume. Use it for data you can rebuild or that the application replicates itself.

## Amazon EFS

Shared, persistent storage that any task in any AZ can mount.

- Use an **EFS access point** per application, so each gets its own directory and POSIX user.
- Turn on **encryption in transit** and **IAM authorization** in the volume config, and give the task role access to the file system.
- Mount targets need a security group that allows NFS (TCP 2049) from the tasks.
- Avoid databases and workloads with many small synchronous writes.

## FSx for Windows File Server

SMB file shares joined to Active Directory, for Windows containers. Supported for Windows tasks on the EC2 launch type only.

## Amazon S3 Files

Mounts an S3 bucket into a task as a file system. Tools that expect files can read and write data that lives in S3, and other systems can keep using the S3 API on the same data.

## Bind mounts and Docker volumes

- **Bind mounts** share a path between containers in the same task, or with the host on EC2. On Fargate they use the task's ephemeral storage.
- **Docker volumes** use Docker volume drivers on EC2 hosts. Not supported on Fargate.

## How to choose

```
Does the data need to outlive the task?
├── No  → Fargate ephemeral storage or a bind mount
└── Yes
    ├── One task needs fast block storage?          → EBS per task
    ├── Many tasks across AZs read and write files? → EFS
    ├── Windows app needs SMB?                      → FSx for Windows File Server (EC2)
    ├── Tools need files, data lives in S3?         → S3 Files
    └── Structured data?                            → RDS, Aurora or DynamoDB
```

## Patterns: real problems and how this solves them

### Share uploaded files between tasks

**Problem.** A CMS saves user uploads on the task's local disk. When the service scales or a task is replaced, files vanish or exist on only one task.

**Solution.** One EFS file system, mounted by every task through an access point that fixes the POSIX user and directory. Each AZ has a mount target, traffic uses TLS and IAM authorization, and AWS Backup takes daily backups.

![CMS tasks in two AZs mount one EFS file system through mount targets; AWS Backup backs it up daily](diagrams/pattern-shared-uploads-efs.drawio.svg)

**Watch out for**

- EFS latency is higher than local disk. Fine for uploads, not for a database.
- For files users download, S3 with CloudFront is often simpler and cheaper.

### Give each task a large, fast scratch disk

**Problem.** Each transcoding job needs hundreds of GB of fast scratch space. Fargate ephemeral storage stops at 200 GiB, and a shared file system is slow and costly for scratch data.

**Solution.** Configure an EBS volume in the ECS service. Every task gets its own new volume at launch, with the size, IOPS and throughput you choose, created from a snapshot that already holds the codecs or models. ECS deletes the volume when the task stops, and results go to S3.

![Transcode tasks poll SQS, each with its own gp3 volume created from a snapshot at launch, and write results to S3](diagrams/pattern-ebs-scratch.drawio.svg)

**Watch out for**

- A volume created from a snapshot loads blocks from S3 on first read, so the first pass is slower.
- A volume belongs to one task in one AZ; it is scratch, not shared storage.
## Checklist

- [ ] Ephemeral storage sized for the task; nothing important kept there
- [ ] EBS volumes from snapshots where tasks need a prepared dataset; termination policy set on purpose
- [ ] EFS with access points, encryption in transit and IAM authorization
- [ ] Backups for EFS and kept EBS volumes through AWS Backup
- [ ] Databases in a managed service, not in a task
