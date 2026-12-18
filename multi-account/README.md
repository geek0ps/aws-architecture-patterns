# Multi-account patterns

Some problems do not belong to one service. These patterns cross account boundaries and combine several services to solve one real problem.

| Pattern | The problem it solves |
|---------|-----------------------|
| [Per-pod egress control](egress-control/README.md) | A compromised package in one pod can send credentials anywhere on the internet |
| [Catch changes made outside Terraform](console-change-detection/README.md) | Someone changes production in the console, and nobody knows until the next apply reverts it |
| [Cells with VPC Lattice](cells-with-vpc-lattice/README.md) | One bad deploy or one heavy tenant takes down every customer at once |
| [Preview environments that delete themselves](self-deleting-previews/README.md) | Forgotten preview stacks keep costing money, and failed teardowns leave orphans behind |
| [Emergency access with no standing admins](break-glass-access/README.md) | Nobody has admin in production until 3 a.m., when nobody can get in, or an old shared key appears |
