# Multi-tenant patterns

Designs for systems that serve many customers from shared infrastructure.

| Pattern | The problem it solves |
|---------|-----------------------|
| [Stop one tenant from delaying everyone](fair-queues/README.md) | One tenant's bulk import fills a shared queue, and every other tenant waits |

See also [cells with VPC Lattice](../multi-account/cells-with-vpc-lattice/README.md), which limits how many tenants one failure can reach.
