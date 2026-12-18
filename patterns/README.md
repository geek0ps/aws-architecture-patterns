# Cross-service patterns

Each pattern solves one real problem by combining several services, often across accounts or clouds. Every pattern lives in its own folder here, with a README and a `diagrams/` folder. The category is only a label in this table, so a pattern never has to fit one folder.

| Category | Pattern | The problem it solves |
|---|---|---|
| Security | [Per-pod egress control](egress-control/README.md) | A compromised package in one pod can send credentials anywhere on the internet |
| Security | [Keyless workload identity](keyless-workload-identity/README.md) | API keys for other clouds and SaaS tools sit in secret stores and keep working after they leak |
| Security | [Emergency access with no standing admins](break-glass-access/README.md) | Nobody has admin in production until 3 a.m., when nobody can get in, or an old shared key appears |
| Governance | [Catch changes made outside Terraform](console-change-detection/README.md) | Someone changes production in the console, and nobody knows until the next apply reverts it |
| Resilience | [Cells with VPC Lattice](cells-with-vpc-lattice/README.md) | One bad deploy or one heavy tenant takes down every customer at once |
| Resilience | [Lose an Availability Zone every week](weekly-az-evacuation/README.md) | "Multi-AZ" is never tested until a zone really fails |
| Multi-tenant | [Stop one tenant from delaying everyone](fair-queues/README.md) | One tenant's bulk import fills a shared queue, and every other tenant waits |
| Delivery and cost | [Preview environments that delete themselves](self-deleting-previews/README.md) | Forgotten preview stacks keep costing money, and failed teardowns leave orphans behind |
