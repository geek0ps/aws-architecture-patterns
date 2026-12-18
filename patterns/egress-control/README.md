# Per-pod egress control across accounts

A compromised npm or PyPI package is running in one of your pods. Where can it send your credentials?

> **Status:** this is a reference design based on AWS documentation as of December 2026. It has not been deployed end to end. [Prove these first](#prove-these-first) lists what to test before you build on it.

![Pods in an EKS account and tasks in an ECS account leave through firewall endpoints to one Network Firewall in the network account, which allows each workload only its own domains and logs everything it drops](diagrams/per-pod-egress-control.drawio.svg)

## The problem

Private subnets with a NAT gateway stop inbound traffic. They do nothing about outbound traffic: any pod can open a connection to any address. A malicious dependency runs inside a pod you trust, reads its environment variables and credentials, and posts them to a server you have never heard of.

A central firewall with CIDR rules only half helps. Pod IPs change all the time and unrelated pods share the same subnets, so the rule becomes "this subnet may reach the sum of everything anyone in it needs".

## Options

| Option | Tells pods apart | Filters by domain | Central across accounts | Gap |
|---|---|---|---|---|
| NAT gateway only | No | No | No | Everything is allowed out |
| Security groups for pods | Yes | No, IPs and ports only | No | Most SaaS APIs do not have stable IPs |
| DNS-based network policies in EKS | Yes | Yes | No, per cluster | EKS Auto Mode nodes only; does not cover ECS |
| Network Firewall with CIDR rules | No, subnets only | Yes | Yes | One pod's exception applies to its neighbours |
| **Network Firewall with container associations** | Yes | Yes | Yes | Cost, and the limits listed below |

**Choose this design when** many accounts run containers, the same rules must cover EKS and ECS, and security needs one place to set policy and see what was blocked. For a single Auto Mode cluster, start with network policies.

## How it works

1. **One way out.** Workload VPCs have no internet gateway or NAT gateway. Their default route points to a firewall endpoint in the same VPC. The firewall, shared from the network account with AWS RAM, runs in NAT/Proxy mode and sends allowed traffic out through its own NAT gateway. No transit gateway is needed.
2. **Rules follow the workload.** A container association subscribes to pod and task start and stop events and keeps an IP set up to date. A rule can then say "`payments` may reach `api.stripe.com`". The default action is drop.
3. **DNS is covered separately.** Queries to the VPC resolver do not pass through Network Firewall, so Route 53 Resolver DNS Firewall handles tunnelling.
4. **So is S3.** Traffic through an S3 gateway endpoint skips the firewall too. The endpoint policy allows only buckets in your organization.
5. **Logs name the workload.** Alert logs include the container association name, not only an IP address that has since been reused.
6. **Overlapping ranges are safe.** Both VPCs here use `10.0.0.0/16`. The `aws_firewall_endpoint_vpc` option limits a rule to traffic that entered through a given VPC's endpoint.

## Five ways out, and what closes each one

| Attempt | Control |
|---|---|
| HTTPS to a raw IP address | Resolved IP validation (was this address returned by our DNS?) and the default drop |
| An allowed domain in the SNI, with the attacker's IP underneath | Resolved IP validation together with the domain rule |
| A domain that only another pod may use | Container associations |
| Data encoded in DNS queries | Route 53 Resolver DNS Firewall Advanced |
| Upload to a bucket outside the organization | S3 endpoint policy with `aws:ResourceOrgID` |

## What a rule looks like

`PAYMENTS` is a container association in account A that tracks pods labelled `app=payments`. The rule group refers to it by ARN.

```
pass tls @PAYMENTS any -> $EXTERNAL_NET 443 (tls.sni; content:"api.stripe.com"; startswith; endswith; flow:to_server; aws_firewall_endpoint_vpc:[vpc-0a1b2c3d4e5f60001]; msg:"payments to Stripe"; sid:1001; rev:1;)
```

This shows the idea, not a complete policy. You also need the default drop action and the resolved IP rules.

## Watch out for

- **Turn off source NAT in the VPC CNI** (`AWS_VPC_K8S_CNI_EXTERNALSNAT=true`). Otherwise the firewall sees the node's IP and no pod rule matches.
- **Fargate tasks cannot be filtered one by one.** ECS attribute filters work only on container instances. A Fargate association covers the whole cluster, so give each trust level its own cluster.
- **Associations live next to their cluster.** The cluster must be in the same account and Region as its container association.
- **Choose "Enable NAT on non-proxy traffic" when you create the firewall.** Routed pod traffic depends on it, and the setting cannot be changed later.
- **Start resolved IP validation in alert mode.** Clients with cached DNS answers fail the check until they look the name up again. AWS suggests about 24 hours.
- **Keep traffic in its own Availability Zone.** A client that reaches a firewall endpoint in another zone fails the resolved IP check.
- **Resolved IP validation is not per pod.** Once any client in scope looks a name up, its address passes the check for every client in that zone. The container association rules are what separate pods.
- **Leave room for AWS-owned buckets.** ECR stores image layers in an S3 bucket outside your organization, so the endpoint policy must allow that bucket or image pulls fail.
- **Keep reference types apart.** One rule group can use container associations or ordinary IP set references, not both. The limit is 30 associations per rule group.
- **Set `HOME_NET` yourself** so it includes the workload VPCs, not only the firewall's own VPC.
- **An allowed domain is still a way out.** A pod that may use `github.com` can push data to any repository there. Seeing the path needs TLS inspection, which is not available on a firewall with endpoints in other accounts.
- **Some traffic never reaches the firewall.** Pods on the same node talk directly, so keep network policies. Pods on the host network use the node's IP and need their own rules.

## Prove these first

The documentation leaves these open, or describes the parts but not the combination:

1. **Sharing associations.** The Network Firewall guide says container associations can be shared through AWS RAM. Check that a rule group in the network account can refer to one owned by a workload account.
2. **Source addresses.** Check that pod IPs, not node IPs, reach the firewall through an endpoint in another account.
3. **DNS from another account.** Check that resolved IP validation recognises answers given to clients in the workload VPCs.
4. **The new pod gap.** Measure how long a new pod waits before the firewall recognises it. With a default drop, its first calls may fail.
5. **The reused IP gap.** Delete an allowed pod, let another take its IP, and check whether the new pod briefly inherits its access.

**If sharing does not work,** run a firewall with its own policy in each workload account, next to its associations. You lose the single policy and pay for more main endpoints.

## Cost

Network Firewall charges per endpoint-hour and per GB. In NAT/Proxy mode, the endpoints in other VPCs cost far less per hour than the firewall's main endpoints, so adding accounts is cheap and the fixed cost is in the network account. At eu-west-1 list prices in December 2026, main endpoints in two Availability Zones come to about $577 a month before traffic. Check [current pricing](https://aws.amazon.com/network-firewall/pricing/).

## Further reading

- [Container associations in AWS Network Firewall](https://docs.aws.amazon.com/network-firewall/latest/developerguide/container-associations.html)
- [Sharing Network Firewall resources](https://docs.aws.amazon.com/network-firewall/latest/developerguide/sharing.html)
- [Filtering traffic by firewall endpoint VPC](https://docs.aws.amazon.com/network-firewall/latest/developerguide/stateful-rule-groups-endpoint-vpc.html)
- [NAT/Proxy firewall requirements](https://docs.aws.amazon.com/network-firewall/latest/developerguide/nfw-proxy-considerations.html)
- [Route 53 resolved IP validation](https://aws.amazon.com/blogs/security/introducing-route-53-resolved-ip-validation-for-aws-network-firewall/)
