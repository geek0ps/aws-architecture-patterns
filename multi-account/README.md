# Multi-account patterns

Some problems do not belong to one service. These patterns cross account boundaries and combine EKS, ECS and networking services to solve one real problem.

| Pattern | The problem it solves |
|---------|-----------------------|
| [Per-pod egress control](egress-control/README.md) | A compromised package in one pod can send credentials anywhere on the internet |
