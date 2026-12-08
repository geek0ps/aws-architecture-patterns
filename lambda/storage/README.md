# Lambda storage

A Lambda function has three kinds of storage: the code it was deployed with, the temporary disk of its execution environment, and external storage it mounts or calls. This guide explains each.

![Lambda storage: a zip package, layers or an ECR image provide the code; the execution environment has the function code and /tmp; the function mounts EFS or S3 Files, which syncs with an S3 bucket, and calls DynamoDB through the SDK](diagrams/lambda-storage.drawio.svg)

## Code and dependencies

| | Zip package | Layers | Container image |
|---|---|---|---|
| **Size** | 50 MB zipped for direct upload; 250 MB unzipped including layers | Up to 5 per function, counted in the 250 MB | Up to 10 GB |
| **Stored in** | Lambda (or S3 for larger uploads) | Lambda | Amazon ECR |
| **Mounted at** | `/var/task` | `/opt` | Image file system |
| **Use it for** | Most functions | Shared libraries and extensions across functions | Large dependencies, ML models, existing container build pipelines |

Container image functions don't use layers. Put shared code in the base image instead.

## Ephemeral storage: /tmp

- 512 MB by default, configurable up to 10,240 MB. Sizes above 512 MB cost extra.
- Private to one execution environment. Lambda reuses warm environments, so files can survive between invocations, but a new environment always starts empty. Use it as a cache, never as the source of truth.
- More than 512 MB of `/tmp` rules out SnapStart.

## Amazon EFS

A shared, persistent file system mounted into the function.

- The function needs VPC config in the same VPC as the EFS mount targets, and an **EFS access point**.
- Many environments and functions can read and write the same files.
- Use it for large reference data, ML models too big for the package, or files that several functions share.
- Not compatible with SnapStart.

## Amazon S3 Files

Mounts an S3 bucket as a file system. File-based code works on S3 data, and changes sync back to the bucket.

- A function mounts either EFS or S3 Files, not both.
- Not available with a Managed Instances capacity provider.
- Not compatible with SnapStart.

## S3 and DynamoDB through the SDK

For most data, call the service API directly:

- **S3** for objects of any size. Stream large objects instead of loading them into memory.
- **DynamoDB** for state, metadata and idempotency records.
- Durable functions keep their own checkpoints, so you don't need a table for workflow state.

## How to choose

```
What does the function need?
├── Scratch space during one invocation    → /tmp
├── Large dependencies                     → container image (up to 10 GB)
├── Shared files, read and write           → EFS
├── File access to data that lives in S3   → S3 Files
└── Objects or records                     → S3 or DynamoDB through the SDK
```

## Approaches compared

Lambda functions keep no state between invocations you can rely on. Pick storage by size, sharing and lifetime.

### Where function data lives

/tmp is fast and private to one execution environment. EFS is shared. S3 holds anything that must outlive the invocation.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. Ephemeral /tmp up to 10 GB](#option-a-ephemeral-tmp-up-to-10-gb) | Each job is independent, fits in 10 GB and 15 minutes, and needs real files. | Storage above 512 MB is billed for the duration of each invocation. |
| [B. EFS mounted in Lambda](#option-b-efs-mounted-in-lambda) | Files are larger than a 10 GB image or /tmp, must be shared across invocations, or change without redeploying. | The function must be in a VPC, with mount targets in its subnets. |
| [C. S3 claim check](#option-c-s3-claim-check) | Payloads are larger than event limits (256 KB for SQS, EventBridge and async invokes). | Each consumer needs read access to the bucket, and every read costs a request. |

#### Option A: Ephemeral /tmp up to 10 GB

![An S3 upload invokes a transcode function that downloads to /tmp, processes with an ffmpeg layer, and uploads renditions to S3](diagrams/pattern-ephemeral-tmp.drawio.svg)

**How it works.** Set ephemeral storage up to 10,240 MB and work on local files: download, process, upload. /tmp survives warm starts as a cache, but is private to one execution environment.

**Choose it when.** Each job is independent, fits in 10 GB and 15 minutes, and needs real files.

**Watch out for**

- Storage above 512 MB is billed for the duration of each invocation.
- Clean up /tmp, or warm invocations may run out of space.

#### Option B: EFS mounted in Lambda

![Hundreds of concurrent inference functions mount one EFS access point; a container task copies new models in from S3](diagrams/pattern-efs-mount.drawio.svg)

**How it works.** The function mounts an EFS access point under /mnt. Every concurrent copy sees the same files, and something else, such as a container task, writes new ones.

**Choose it when.** Files are larger than a 10 GB image or /tmp, must be shared across invocations, or change without redeploying.

**Watch out for**

- The function must be in a VPC, with mount targets in its subnets.
- First reads are slower than local disk; keep hot files small or cache them in /tmp.

#### Option C: S3 claim check

![A producer writes the payload to S3 and sends a small EventBridge event; consumers read the object only if they need it](diagrams/pattern-claim-check.drawio.svg)

**How it works.** The claim check pattern. The producer writes the payload to S3 under a unique key and sends only a small event with the bucket, key, size and checksum. Consumers fetch the object when they need it, and a lifecycle rule deletes old payloads.

**Choose it when.** Payloads are larger than event limits (256 KB for SQS, EventBridge and async invokes).

**Watch out for**

- Each consumer needs read access to the bucket, and every read costs a request.
- Never overwrite a key; late consumers must read the version the event points to.

### More patterns: real problems and how to solve them

#### Make retried events safe to process twice

![A payment function claims an idempotency key in DynamoDB before charging, so a duplicate SQS message returns the first result](diagrams/pattern-idempotency.drawio.svg)

**Problem.** SQS delivers at least once. After a timeout, the same payment message is processed twice and the customer is charged twice.

**Solution.** Before doing the work, the function writes an IN_PROGRESS record to a DynamoDB idempotency table with a conditional put. Duplicates find the record and return the saved result instead of charging again. Powertools for AWS Lambda implements this, and the record expires with a TTL.

**Watch out for**

- Choose the key carefully: it must be the same for a retry and different for a genuinely new request.
- Pass an idempotency key to external APIs too, in case the function times out after charging.
## Checklist

- [ ] Packages small; shared code in layers (zip) or the base image (containers)
- [ ] `/tmp` used only as a cache
- [ ] EFS or S3 Files only where file semantics are needed; access points for EFS
- [ ] Data of record in S3, DynamoDB or a database, not in the environment
