# Cells with VPC Lattice

One bad deploy, one tenant's runaway import, one poison request. How many of your customers does it take down?

> **Status:** this is a reference design based on AWS documentation as of December 2026. It has not been deployed end to end. [Prove these first](#prove-these-first) lists what to test before you build on it.

![Tenants reach a CloudFront cell router that looks up each tenant's cell in KeyValueStore. Each cell is its own account with an ALB, an EKS service, a VPC Lattice service network joining ECS and Lambda services, and its own database. A control plane account places and moves tenants](diagrams/cells-with-vpc-lattice.drawio.svg)

## The problem

Most systems run one copy of everything, shared by every customer. Multi-AZ protects you from a data centre failing, but not from your own changes or your own customers. A bad release, a schema migration that locks a table, or one tenant sending ten times its normal load hits everyone at once.

A cell-based architecture runs several complete copies of the system, called cells, and gives each tenant a home cell. A failure inside a cell stays inside it. The hard parts are routing tenants to cells, keeping every cell wired the same way, and moving tenants between cells.

## Options

| Option | A bad deploy hits | One tenant's load hits | Cost per extra copy | Gap |
|---|---|---|---|---|
| One shared stack | Everyone | Everyone | None | The whole system is one fault domain |
| Multi-AZ or multi-Region copy | Everyone (same code everywhere) | Everyone | Medium to high | Protects against AWS failures, not your own |
| A stack per tenant (silo) | One tenant | One tenant | High for every tenant | Hundreds of stacks to run and upgrade |
| **Cells: a pool of tenants per cell** | One cell | One cell | Fixed per cell | Routing and tenant moves |
| Cells with shuffle sharding | A few tenants | A few tenants | Fixed per cell | Only for stateless tiers; see below |

**Choose this design when** you serve many tenants from one system and an outage of the whole system is the risk you most need to reduce. With a handful of large tenants, give each its own stack instead.

## How it works

1. **Route by tenant, at the edge.** A CloudFront Function on viewer request reads the tenant from the host name (`acme.app.example.com`) or a header. It looks up the tenant's cell in CloudFront KeyValueStore and calls `cf.updateRequestOrigin()` to send the request to that cell's ingress. The router holds a lookup and nothing else.
2. **A cell is a full copy.** Each cell has its own account, VPC, ingress, services and database, built from one template. Cells don't call each other. Each cell also gets its own service quotas, so one cell can't exhaust another's.
3. **Same wiring in every cell, with Lattice.** Inside a cell, `orders` on EKS calls `inventory` on ECS and `pricing` on Lambda through the cell's own VPC Lattice service network. The template creates the same service names in every cell, so code and configuration don't change between cells. The service network's auth policy only allows principals from the cell's own account. Even if two cells use the same CIDR range, there is no path between them.
4. **Deploy one cell at a time.** Cell 1 holds internal and test tenants and gets every change first. After it bakes, the pipeline moves on in waves (for example 10%, 50%, then all cells). Alarms carry a cell dimension, and any cell in alarm stops the wave.
5. **Place and move tenants.** A control plane in its own account records which tenant lives where, places new tenants in cells with room, and publishes the map to KeyValueStore. To move a tenant that has outgrown its cell: **clone** its data to the new cell, **flip** the new copy to be the authoritative one, **redirect** by updating the map, and **forget** the old copy.

## What a cell contains

| Part | Per cell | Shared |
|---|---|---|
| Account, VPC, ALB | Yes | |
| EKS cluster, ECS cluster, Lambda functions | Yes | |
| VPC Lattice service network and services | Yes | |
| Database | Yes | |
| Router (CloudFront and KeyValueStore) | | Yes, kept as simple as possible |
| Control plane (placement, moves) | | Yes, off the request path |
| CI/CD pipeline and container images | | Yes, but it deploys cell by cell |

## Router function

```javascript
import cf from 'cloudfront';
const kvs = cf.kvs('<key-value-store-id>');

async function handler(event) {
  const tenant = event.request.headers.host.value.split('.')[0];
  let cell;
  try {
    cell = await kvs.get(tenant);              // "cell-2.ingress.example.com"
  } catch (e) {
    return { statusCode: 404, statusDescription: 'Unknown tenant' };
  }
  cf.updateRequestOrigin({ domainName: cell });
  return event.request;
}
```

This shows the idea, not a complete router. Add a header that the cell's ALB checks, so requests can only arrive through CloudFront.

## Shuffle sharding, for stateless tiers

Cells partition tenants: two tenants in the same cell share its fate. For stateless parts, such as a fleet of API workers in front of the cell, you can go further. Give each tenant a random pair out of eight worker groups. Any two tenants then rarely share both groups, so a tenant whose requests crash workers takes down only its own pair. Keep stateful parts, such as the database, in plain cells.

## Watch out for

- **`updateRequestOrigin()` can't target VPC origins.** Each cell's ingress must be reachable from CloudFront over the internet. Allow only the CloudFront origin-facing managed prefix list in the ALB's security group, and check a secret header too.
- **The router is shared.** It is the one place a bug reaches every cell. Change it rarely, keep it to a lookup, and never put business logic in it.
- **Know what happens to unknown tenants.** Decide whether an unknown tenant gets a 404 or goes to a sign-up cell. Never fall back to "cell 1", or one mistake overloads your canary.
- **Map updates take a few seconds to reach every edge.** During a tenant move, the old cell must redirect or briefly accept requests for that tenant.
- **Cross-cell features become asynchronous.** Billing, analytics and admin views that need every tenant read exported data (for example from S3), not live calls into each cell.
- **Fix a maximum cell size, and test at it.** Add cells instead of growing them, so the load tests you ran still apply.
- **Per-cell cost is fixed.** Every cell pays for its own EKS control plane, ALB, Lattice services, NAT and database, however few tenants it has.
- **Dashboards need a cell dimension.** Without it, one failing cell averages out into a healthy-looking graph.

## Prove these first

1. **Propagation time.** Measure how long a KeyValueStore update takes to reach every edge location, and plan tenant moves around it.
2. **Origin switching with TLS.** Check that the certificate, host header and SNI line up when the function switches between cell ALBs.
3. **Auth policies.** Check that a principal from cell 2 is denied by cell 1's service network policy, even with a valid SigV4 signature.
4. **A real move.** Move a test tenant with writes running, and count lost or duplicated writes.

## Cost

Each cell adds a fixed amount: an EKS control plane ($0.10 an hour, about $73 a month), an ALB, VPC Lattice service and data charges, NAT and a database. Start with three cells (one canary, two production) and size them so that one cell's tenants could move into the others. The router adds CloudFront Functions and KeyValueStore reads per request. Check current [VPC Lattice](https://aws.amazon.com/vpc/lattice/pricing/) and [CloudFront](https://aws.amazon.com/cloudfront/pricing/) pricing.

## Further reading

- [Reducing the scope of impact with cell-based architecture](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/reducing-scope-of-impact-with-cell-based-architecture.html)
- [Cell routing](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/cell-routing.html) and [cell migration](https://docs.aws.amazon.com/wellarchitected/latest/reducing-scope-of-impact-with-cell-based-architecture/cell-migration.html)
- [CloudFront origin modification helpers](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/helper-functions-origin-modification.html)
- [CloudFront KeyValueStore](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/kvs-with-functions.html)
- [VPC Lattice auth policies](https://docs.aws.amazon.com/vpc-lattice/latest/ug/auth-policies.html)
- [Shuffle sharding](https://aws.amazon.com/builders-library/workload-isolation-using-shuffle-sharding/)
