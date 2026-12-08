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

## Approaches compared

Tasks should be stateless where they can. When they need storage, pick by lifetime and by who shares it.

### Where task data lives

Ephemeral storage and EBS live and die with one task. EFS is shared between tasks. S3 is for objects that outlive everything.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Ephemeral volume shared by containers](#option-a-ephemeral-volume-shared-by-containers) | Containers in one task hand files to each other, and the data can be rebuilt. | Everything is lost when the task stops. |
| [B. EBS volume per task](#option-b-ebs-volume-per-task) | Each task needs a large, fast disk of its own, up to 64 TiB, that does not outlive the task (or starts from a snapshot). | A volume created from a snapshot loads blocks from S3 on first read, so the first pass is slower. |
| [C. EFS shared by tasks](#option-c-efs-shared-by-tasks) | Many tasks need the same files at once, across AZs. | EFS latency is higher than local disk. Fine for uploads, not for a database. |
| [D. S3 with presigned URLs](#option-d-s3-with-presigned-urls) | Users upload or download large files and you want stateless tasks. | Validate the file after upload; a presigned URL only limits the key and lifetime. |

#### Option A: Ephemeral volume shared by containers

![An init container downloads inputs to a shared bind-mount volume, the app processes them, and a sidecar uploads results to S3](diagrams/pattern-ephemeral-shared.drawio.svg)

**How it works.** Containers in one task share a bind-mount volume on Fargate's ephemeral storage (20 GiB by default, up to 200 GiB, encrypted, optionally with your KMS key). An init container prepares files, the app waits for it with dependsOn, and a sidecar ships results.

**Choose it when.** Containers in one task hand files to each other, and the data can be rebuilt.

**Watch out for**

- Everything is lost when the task stops.
- Not shared between tasks; use EFS for that.

#### Option B: EBS volume per task

![Transcode tasks poll SQS, each with its own gp3 volume created from a snapshot at launch, and write results to S3](diagrams/pattern-ebs-scratch.drawio.svg)

**How it works.** Configure an EBS volume in the ECS service. Every task gets its own new volume at launch, with the size, IOPS and throughput you choose, created from a snapshot that already holds the codecs or models. ECS deletes the volume when the task stops, and results go to S3.

**Choose it when.** Each task needs a large, fast disk of its own, up to 64 TiB, that does not outlive the task (or starts from a snapshot).

**Watch out for**

- A volume created from a snapshot loads blocks from S3 on first read, so the first pass is slower.
- A volume belongs to one task in one AZ; it is scratch, not shared storage.

#### Option C: EFS shared by tasks

![CMS tasks in two AZs mount one EFS file system through mount targets; AWS Backup backs it up daily](diagrams/pattern-shared-uploads-efs.drawio.svg)

**How it works.** One EFS file system, mounted by every task through an access point that fixes the POSIX user and directory. Each AZ has a mount target, traffic uses TLS and IAM authorization, and AWS Backup takes daily backups.

**Choose it when.** Many tasks need the same files at once, across AZs.

**Watch out for**

- EFS latency is higher than local disk. Fine for uploads, not for a database.
- For files users download, S3 with CloudFront is often simpler and cheaper.

#### Option D: S3 with presigned URLs

![The API service returns a presigned URL, the browser uploads straight to S3, and S3 events queue work for a worker service](diagrams/pattern-s3-presigned.drawio.svg)

**How it works.** The API returns a short-lived presigned URL and the client uploads straight to S3. S3 sends an event per object to SQS, and a worker service reads through a gateway endpoint and records metadata.

**Choose it when.** Users upload or download large files and you want stateless tasks.

**Watch out for**

- Validate the file after upload; a presigned URL only limits the key and lifetime.
- Set CORS on the bucket for browser uploads.
## Checklist

- [ ] Ephemeral storage sized for the task; nothing important kept there
- [ ] EBS volumes from snapshots where tasks need a prepared dataset; termination policy set on purpose
- [ ] EFS with access points, encryption in transit and IAM authorization
- [ ] Backups for EFS and kept EBS volumes through AWS Backup
- [ ] Databases in a managed service, not in a task
