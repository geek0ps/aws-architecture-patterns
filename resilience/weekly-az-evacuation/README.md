# Lose an Availability Zone every week, on purpose

Your system runs in three Availability Zones. Have you ever watched it run on two?

> **Status:** this is a reference design based on AWS documentation as of December 2026. It has not been deployed end to end. [Prove these first](#prove-these-first) lists what to test before you build on it.

![Zonal autoshift runs a weekly practice run that shifts ALB and EKS traffic away from one Availability Zone for 30 minutes. Outcome alarms on error rate and latency end the run if customers notice, a blocking alarm prevents runs during deploys and incidents, and failed runs open a ticket. FIS tests a full power interruption in staging every month](diagrams/weekly-az-evacuation.drawio.svg)

## The problem

"Multi-AZ" is usually a claim about where things were placed, not a tested result. When a zone really fails, teams discover things like:

- the node group had no spare room, and the scale-out took longer than the outage;
- a topology spread constraint or a persistent volume pinned pods to the failed zone;
- an internal service, cache or NAT gateway existed in one zone only;
- retries from the healthy zones overloaded the database.

Each of these only shows up when a zone is actually gone. Testing it once a year in a game day finds them too late, and the results go stale with the next change.

## Options

| Option | How often | Moves real traffic | Breaks things | Gap |
|---|---|---|---|---|
| Annual game day | Yearly | Sometimes | Sometimes | Out of date by the next release |
| FIS AZ power interruption | When you run it | Yes | Yes: instances stop, volumes pause | Heavy for production every week |
| Manual zonal shift during an incident | Only when it happens | Yes | No | First real test is during the outage |
| **Zonal autoshift practice runs** | Weekly, automatic | Yes, for 30 minutes | No: capacity stays running | Doesn't test the data tier |
| **Practice runs plus FIS in staging** | Weekly plus monthly | Yes | In staging | This design |

**Choose this design when** your service already runs in several zones behind ALB, NLB or EKS, and you want proof each week that losing one zone doesn't hurt customers.

## How it works

1. **Turn on zonal shift, then autoshift.** Enable the ARC integration on the load balancer (`zonal_shift.config.enabled`) and on the EKS cluster (`--zonal-shift-config enabled=true`). Then enable zonal autoshift for each resource. Autoshift lets AWS shift traffic away from a zone when it detects an impairment. It requires a practice run configuration, and AWS then runs a 30-minute practice run each week.
2. **Carry a zone's load with the other two.** With three zones, each zone must be able to carry half the peak load, and that capacity must already be running. A practice run, like a real outage, doesn't wait for a scale-out. This is called static stability.
3. **Customers decide pass or fail.** You must give at least one outcome alarm. Use what customers feel: the 5xx rate and p99 latency at the load balancer, or your SLO burn rate. If an outcome alarm fires, ARC ends the shift and records the run as `FAILED`.
4. **Never drill during trouble.** A blocking alarm, such as "a deployment is in progress" or "an incident is open", stops runs from starting and ends one in progress. Blocked dates and time windows cover peak days and change freezes.
5. **Failures become tickets.** Practice run results arrive as EventBridge events. Route `FAILED` runs to a ticket with the zone, the time and the alarm that fired, and treat them like a failed test.
6. **Test what a shift can't, in staging.** A zonal shift moves traffic; it doesn't break anything. Once a month in staging, run the FIS "AZ Availability: Power Interruption" scenario, which stops instances and tests database failover and recovery.

## What happens during a shift

| Layer | What changes |
|---|---|
| ALB or NLB | The zone's load balancer IP leaves DNS, and other zones stop sending requests to targets there |
| EKS | Nodes in the zone are cordoned, and their pod endpoints are removed from EndpointSlices, so service-to-service traffic moves too |
| EKS managed node groups | AZ rebalancing is suspended and new nodes launch only in the other zones |
| Pods and nodes in the zone | Nothing: they keep running, so full capacity is back the moment the shift ends |
| Aurora, RDS, ElastiCache | Nothing. A writer in the shifted zone stays the writer |

## Watch out for

- **The data tier is not shifted.** If the database writer is in the shifted zone, every request still crosses into it. That is fine for a practice run, but it means the run says nothing about database failover. That's what the FIS test in staging is for.
- **Pick outcome alarms that react to losing a zone.** An alarm that never fires makes every run pass. Check in staging that the alarm fires when you remove capacity on purpose.
- **NLB in front of ALB:** start shifts on the NLB. A shift on the ALB alone isn't seen by the NLB, which keeps sending traffic to it.
- **Single-zone target groups can't be shifted.** Find them before you turn this on.
- **Strict scheduling rules fight the shift.** Pods with `whenUnsatisfiable: DoNotSchedule` spread constraints, zonal volumes or node affinity for one zone stay pending during a shift. Look for pending pods after the first runs.
- **ECS services behind the ALB** move their incoming traffic with the ALB, but calls between ECS services don't go through it. Check where those calls go during a run.
- **Tell people.** The first runs will find problems. Announce the schedule and start with blocked windows around busy hours.

## Prove these first

1. **Runs across resources.** Check whether practice runs for the ALB and the EKS cluster shift the same zone at the same time. If they don't, run your own weekly drill instead: an EventBridge Scheduler schedule starts a Step Functions workflow that calls `StartZonalShift` on both resources for the same zone, with a 30-minute expiry, and cancels it if an alarm fires.
2. **Your alarm fires.** Remove a zone's worth of capacity in staging and check that the outcome alarm goes into `ALARM` before customers would notice.
3. **Capacity math.** Run at peak load on two zones in staging. Measure CPU, memory, connection pools and database connections.
4. **Return to normal.** Watch the end of a shift: traffic returns to the zone at once, and caches and connection pools there are cold.

## Cost

Zonal shift and zonal autoshift have no separate charge. The real cost is the spare capacity: running each of three zones at about two-thirds of its size so that two can carry the load. FIS is charged per action-minute, and a monthly staging run costs little. Check current [ARC](https://aws.amazon.com/application-recovery-controller/pricing/) and [FIS](https://aws.amazon.com/fis/pricing/) pricing.

## Further reading

- [Zonal autoshift and practice runs](https://docs.aws.amazon.com/r53recovery/latest/dg/arc-zonal-autoshift.how-it-works.html)
- [Alarms for practice runs](https://docs.aws.amazon.com/r53recovery/latest/dg/arc-zonal-autoshift.how-it-works.alarms.html)
- [Zonal shift for Application Load Balancers](https://docs.aws.amazon.com/r53recovery/latest/dg/arc-zonal-shift.resource-types.app-load-balancers.html)
- [ARC zonal shift in Amazon EKS](https://docs.aws.amazon.com/eks/latest/userguide/zone-shift.html)
- [Running multi-day AZ evacuation drills with ARC zonal shift](https://aws.amazon.com/blogs/architecture/running-multi-day-az-evacuation-drills-with-arc-zonal-shift/)
- [FIS scenario library: AZ Availability: Power Interruption](https://docs.aws.amazon.com/fis/latest/userguide/az-availability-scenario.html)
- [Static stability using Availability Zones](https://aws.amazon.com/builders-library/static-stability-using-availability-zones/)
