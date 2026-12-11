# Canary releases through the VPC Lattice gateway

Your callers are in other VPCs. How do you give a new version 20% of their traffic, without a load balancer and peering for every service?

> **Status:** tested in December 2026 on one EKS cluster, with the caller in the same VPC. Versions: Kubernetes 1.37, AWS Gateway API Controller v2.3.0, Argo Rollouts v1.11.0, its Gateway API plugin v0.18.0 and Gateway API v1.5.0. [What was not tested](#what-was-not-tested) lists the rest.

![Argo Rollouts sets weights on an HTTPRoute, the AWS Gateway API Controller copies them to a VPC Lattice service, and callers in another VPC are split 80/20 between stable and canary pods](diagrams/vpc-lattice-gateway.drawio.svg)

## How it works

1. **Start a canary.** A new image makes Argo Rollouts start canary pods next to the stable ones.
2. **Set the weights.** The Gateway API plugin writes the new split to the `HTTPRoute`.
3. **Copy it to Lattice.** The AWS Gateway API Controller turns the route into Lattice listener rules. It gets its IAM role from EKS Pod Identity.
4. **Call by name.** Callers use one DNS name that does not change during a release.
5. **Split the traffic.** Lattice sends each request to the stable or canary pods by weight, straight to pod IPs.

| Kubernetes object | What it becomes in Lattice |
|---|---|
| `Gateway` | A link to the service network with the same name |
| `HTTPRoute` | A Lattice service with its own DNS name |
| Route rule | A listener rule |
| `Service` in `backendRefs` | A target group of pod IPs |

## When to choose it

| Option | Choose it when |
|---|---|
| [ALB with Argo Rollouts](../../deployment-architectures/README.md#option-c-canary-releases-with-argo-rollouts) | Callers come from the internet, or share the VPC with the service |
| **VPC Lattice with Argo Rollouts** | Callers are services in other VPCs or accounts, especially when CIDRs overlap |

## What the tests showed

| Test | Result |
|---|---|
| Weighted canary | Works. 209 of 1,000 requests reached the canary at 20%, and 519 of 1,000 at 50% |
| Total weight of 1,000, for steps below 1% | Fails. Lattice rejects the weight of 1,000 and keeps its old rule. The next release should have had 0% of traffic and got 49% |
| Header rule, exact match | Works only with the priorities below. Without them the main rule is checked first and the header does nothing |
| Header rule, prefix match | Fails. The controller cannot build the route, so the whole canary is skipped and everyone moves to the new version at once |

In both failures, Argo Rollouts reported the release as healthy and the route still said `Accepted`. The only signs were a `FailedDeployModel` or `FailedBuildModel` event on the route and errors in the controller log.

## Settings that matter

**Keep weights at 999 or below.** The default total of 100 is fine. If you need steps smaller than 1%, set `maxTrafficWeight: 999`, not 1,000 or more.

**Set priorities if you use header routes.** The plugin adds its header rule after your own rule, and Lattice checks the lowest number first. These annotations put the header rule first:

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: demo
  annotations:
    application-networking.k8s.aws/rule-0-priority: "50"   # your rule
    application-networking.k8s.aws/rule-1-priority: "10"   # the plugin's header rule
spec:
  parentRefs:
    - name: my-service-network   # the Gateway, named after the service network
  rules:
    - backendRefs:
        - { name: demo-stable, port: 80 }
        - { name: demo-canary, port: 80 }
```

This is for a route with one rule of your own. With more, give each rule a unique number and keep the header rule lowest.

## Watch out for

- **Alert on failed route events.** A healthy Rollout does not prove that Lattice took the change. Alert on `FailedDeployModel` and `FailedBuildModel`, or compare the live rule with `aws vpc-lattice get-rule`.
- **Open the security group.** Pods must accept traffic from the `com.amazonaws.<region>.vpc-lattice` managed prefix list.
- **Restart Argo Rollouts after adding the plugin.** It loads plugins only when it starts.
- **Delete the Kubernetes objects before the cluster.** The controller creates the Lattice services and target groups, so Terraform does not know about them.

## What was not tested

- Callers in another VPC or account. [vpc-lattice-eks-ecs-lambda](https://github.com/geek0ps/vpc-lattice-eks-ecs-lambda) covers that, along with IAM auth policies, but without canaries.
- HTTPS, gRPC and custom domain names.
- Automatic rollback from metrics. Every step here was promoted or aborted by hand.

## Cost

Lattice charges per service-hour, per GB and per request. Both versions sit behind one Lattice service, so a canary does not add a second service-hour charge. Check [current pricing](https://aws.amazon.com/vpc/lattice/pricing/).

## Further reading

- [AWS Gateway API Controller](https://www.gateway-api-controller.eks.aws.dev/)
- [Argo Rollouts Gateway API plugin](https://rollouts-plugin-trafficrouter-gatewayapi.readthedocs.io/)
- [VPC Lattice listener rules](https://docs.aws.amazon.com/vpc-lattice/latest/ug/listener-rules.html)
