# EKS storage

Pods are temporary. Anything that must outlive a pod needs a volume backed by an AWS storage service. Each service has a CSI driver that turns a `PersistentVolumeClaim` into real storage. This guide explains what each one is for.

![Storage options by access pattern: EBS gives one pod in one AZ a block volume; EFS gives many pods in all AZs a shared NFS file system; FSx for Lustre feeds ML and HPC jobs from S3; FSx for NetApp ONTAP and OpenZFS serve enterprise file workloads; Mountpoint for S3 mounts a bucket for read-heavy access](diagrams/eks-storage.drawio.svg)

## The options

| | EBS CSI | EFS CSI | FSx for Lustre | FSx for NetApp ONTAP | FSx for OpenZFS | Mountpoint for S3 |
|---|---|---|---|---|---|---|
| **Type** | Block | File (NFS) | Parallel file system | File and block (NFS, SMB, iSCSI) | File (NFS) | Object store mounted as files |
| **Access mode** | `ReadWriteOnce` | `ReadWriteMany` | `ReadWriteMany` | `ReadWriteMany` | `ReadWriteMany` | `ReadWriteMany` (reads), limited writes |
| **AZ scope** | One AZ | All AZs in the Region | One AZ | One AZ or Multi-AZ | One AZ or Multi-AZ | Regional |
| **Latency** | Sub-millisecond | Low milliseconds | Sub-millisecond | Sub-millisecond | Sub-millisecond | Tens of milliseconds |
| **Scaling** | Up to 64 TiB per volume | Grows and shrinks automatically | Hundreds of GB/s throughput | Up to petabytes, tiered to capacity pool | Up to hundreds of TiB | Effectively unlimited |
| **Fargate** | No | Yes | No | No | No | No |
| **Pricing** | Provisioned GB plus IOPS/throughput (gp3) | Per GB stored; Elastic throughput per GB transferred | Provisioned capacity and throughput | Provisioned SSD plus capacity pool usage | Provisioned capacity and throughput | S3 storage and requests |
| **Typical use** | Databases, Kafka, Prometheus, anything with one writer | Shared content, home directories, CMS uploads, ML notebooks | ML training, HPC, genomics | Lift-and-shift enterprise apps, Windows shares, data with snapshots and clones | Linux apps that expect ZFS features and low latency | Read-heavy data: model weights, datasets, logs for analysis |

## Amazon EBS (EBS CSI driver)

The default for stateful workloads with a single writer.

- Use **gp3**. It decouples IOPS and throughput from size, and is about 20% cheaper per GB than gp2. Use io2 Block Express for the most demanding databases.
- A volume lives in one AZ. Set `volumeBindingMode: WaitForFirstConsumer` on the StorageClass so the volume is created in the AZ where the pod is scheduled.
- For high availability, run a replicated application (a StatefulSet of a database that replicates itself, such as PostgreSQL with Patroni or Kafka) with one volume per replica in different AZs. Don't try to move one EBS volume between AZs.
- Snapshots: install the snapshot controller and use `VolumeSnapshot` objects, or protect volumes with AWS Backup.
- Turn on encryption by default (`encrypted: "true"` and an optional KMS key in the StorageClass).
- EKS Auto Mode has EBS support built in. Use the provisioner `ebs.csi.eks.amazonaws.com` instead of installing the add-on.

## Amazon EFS (EFS CSI driver)

Shared storage that every pod in every AZ can mount at once.

- Dynamic provisioning creates one **EFS access point** per PVC, all on a single file system. Each access point gets its own directory and POSIX user, so tenants don't see each other's files.
- Use **Elastic throughput** unless the workload is steady enough for Provisioned throughput.
- Per-operation latency is higher than EBS. Avoid running databases or anything that does many small synchronous writes on EFS.
- Mount targets need a security group that allows NFS (TCP 2049) from nodes or pods.
- It is the only persistent volume option on Fargate.

## Amazon FSx

Pick FSx when EFS isn't fast enough or the workload needs a specific file system.

- **FSx for Lustre:** Link the file system to an S3 bucket. Files load lazily from S3 on first read and can be exported back. Built for ML training and HPC that need very high throughput. Scratch file systems are cheaper but don't replicate data; persistent file systems do.
- **FSx for NetApp ONTAP:** Managed through NetApp's Trident CSI driver. Gives NFS, SMB and iSCSI from one system, plus snapshots, clones, SnapMirror replication and automatic tiering of cold data. A good fit when migrating from on-premises NetApp.
- **FSx for OpenZFS:** NFS with ZFS snapshots and clones, and very low latency. Good for Linux apps moved from ZFS or NFS servers.

## Mountpoint for Amazon S3 (S3 CSI driver)

Mounts an S3 bucket into a pod as a file system.

- Fast for large sequential reads, and many pods can read the same objects. It scales with S3, not with a file server.
- It is not a POSIX file system. It can create new files and, on directory buckets, append to them, but it can't edit files in place, rename them on general purpose buckets, or lock them. Applications must be written for that.
- Version 2 of the driver runs Mountpoint in its own pods (not on the host) and can share a local cache between pods on a node, which speeds up repeated reads.
- Access uses the pod's IAM role (Pod Identity or IRSA), so you can scope each workload to its own bucket or prefix.

## Amazon S3 Files (EFS CSI driver)

S3 Files presents an S3 bucket as a shared file system with file semantics, and keeps the files and the bucket in sync. On EKS you mount it through the EFS CSI driver.

- Use it when tools expect files but the data of record lives in S3: data preparation, ML pipelines, media processing.
- Unlike Mountpoint for S3, it supports partial updates, appends and renames. Changes are staged in the file system and then written to S3.
- A directory rename is instant on the file system but copies and deletes every object under that prefix in S3. Avoid renaming large directories.
- Applications can keep using the S3 API on the same data.

## How to choose

```
Does the data need to outlive the pod?
├── No  → emptyDir or the node's instance store
└── Yes
    ├── Is it a database or single-writer app?        → EBS (gp3)
    ├── Do many pods across AZs need to read and write? → EFS
    ├── Is it an ML/HPC job reading lots of data fast? → FSx for Lustre (linked to S3)
    ├── Is it mostly reading large objects?            → Mountpoint for S3
    ├── Is it S3 data that tools must edit as files?   → S3 Files
    └── Do you need SMB, NetApp or ZFS features?       → FSx for ONTAP or OpenZFS
```

Also ask whether the data belongs in Kubernetes at all. A managed database (RDS, Aurora, DynamoDB) or a managed queue (SQS, MSK) usually costs less to run than a StatefulSet on EBS, and takes backup and failover off your plate.

## Approaches compared

Most pods should be stateless. When they are not, the choice is about who shares the data and how it is read.

### Where pod data lives

Block storage belongs to one pod in one AZ. File systems are shared. S3 is cheapest and largest, but is not a full file system.

| Option | Choose it when | Watch out |
|---|---|---|
| [A. EBS volumes per pod (StatefulSet)](#option-a-ebs-volumes-per-pod-statefulset) | One pod needs its own fast block storage: databases, queues, search indexes. | You own failover, upgrades and tuning. Amazon RDS or Aurora is simpler unless you need something they do not offer. |
| [B. EFS with the EFS CSI driver](#option-b-efs-with-the-efs-csi-driver) | Several pods need the same files at once (uploads, CMS media, shared config), across AZs or on Fargate. | Per-operation latency is higher than EBS; avoid databases and small random writes. |
| [C. FSx for Lustre linked to S3](#option-c-fsx-for-lustre-linked-to-s3) | Many pods read large datasets at high throughput, such as GPU training. | Lustre is billed while it exists. Create it for a training run and delete it afterwards; S3 keeps the data. |
| [D. Mountpoint for Amazon S3 CSI driver](#option-d-mountpoint-for-amazon-s3-csi-driver) | Data already lives in S3 and access is mostly large sequential reads: models, media, datasets. | No renames, appends or locks; writes only create new objects. |

#### Option A: EBS volumes per pod (StatefulSet)

![A three-replica PostgreSQL StatefulSet with a gp3 volume per AZ, database replication, and AWS Backup with a cross-Region copy](diagrams/pattern-stateful-database.drawio.svg)

**How it works.** A StatefulSet with one replica per AZ. volumeClaimTemplates give each pod its own gp3 EBS volume in its AZ, and the database replicates between replicas, because an EBS volume never leaves its AZ. AWS Backup takes scheduled composite backups of the cluster state and the volumes and copies them to a second Region.

**Choose it when.** One pod needs its own fast block storage: databases, queues, search indexes.

**Watch out for**

- You own failover, upgrades and tuning. Amazon RDS or Aurora is simpler unless you need something they do not offer.
- Use an operator (for example CloudNativePG) to handle promotion and replica rebuilds.

#### Option B: EFS with the EFS CSI driver

![Pods in two AZs mount one EFS file system read-write through mount targets; the CSI driver creates an access point per PVC and AWS Backup protects it](diagrams/pattern-efs-shared.drawio.svg)

**How it works.** The EFS CSI driver creates an access point per PVC, with its own directory and POSIX user. Pods on any node in any AZ mount it read-write at the same time through a mount target in their AZ.

**Choose it when.** Several pods need the same files at once (uploads, CMS media, shared config), across AZs or on Fargate.

**Watch out for**

- Per-operation latency is higher than EBS; avoid databases and small random writes.
- Lifecycle policies move cold files to cheaper classes; turn them on.

#### Option C: FSx for Lustre linked to S3

![S3 linked to FSx for Lustre feeds GPU training pods; inference pods mount S3 read-only with Mountpoint](diagrams/pattern-ml-training-data.drawio.svg)

**How it works.** FSx for Lustre linked to the S3 bucket with a data repository association. Files load from S3 on first read, all training pods share one mount through the FSx CSI driver, and new checkpoints export back to S3. Inference pods read model weights straight from S3 with the Mountpoint for S3 CSI driver.

**Choose it when.** Many pods read large datasets at high throughput, such as GPU training.

**Watch out for**

- Lustre is billed while it exists. Create it for a training run and delete it afterwards; S3 keeps the data.
- Mountpoint does not support every POSIX operation and supports only static provisioning.

#### Option D: Mountpoint for Amazon S3 CSI driver

![Inference pods mount an S3 bucket read-only through the Mountpoint CSI driver, with S3 Express One Zone for hot data](diagrams/pattern-mountpoint-s3.drawio.svg)

**How it works.** The Mountpoint for Amazon S3 CSI driver mounts a bucket (or prefix) as a file system. Reads become parallel ranged GETs, so large files stream straight from S3 with no copy step.

**Choose it when.** Data already lives in S3 and access is mostly large sequential reads: models, media, datasets.

**Watch out for**

- No renames, appends or locks; writes only create new objects.
- Static provisioning only: a PV points at an existing bucket.
## Checklist

- [ ] Default StorageClass is gp3, encrypted, `WaitForFirstConsumer`
- [ ] Stateful apps replicate across AZs at the application level
- [ ] Backups for EBS and EFS through AWS Backup or `VolumeSnapshot`
- [ ] EFS access points per tenant, with NFS allowed only from the cluster
- [ ] CSI drivers installed as EKS add-ons, with IAM through Pod Identity
- [ ] `reclaimPolicy: Retain` for volumes you can't afford to lose to a deleted PVC
