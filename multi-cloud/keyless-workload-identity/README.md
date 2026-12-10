# Keyless workload identity: AWS, peers, SaaS and Google Cloud

A pod reads from S3, calls another service, posts to a SaaS API and writes to Google Cloud. How does it prove who it is to all four without a single stored secret?

> **Status:** this is a reference design based on AWS and Google documentation as of December 2026. It has not been deployed end to end. Agent and workload identity in IAM, which AWS also calls IAM for agents, is in **preview** and may change. [Prove these first](#prove-these-first) lists what to test.

![A checkout pod gets its identity from the EKS Pod Identity Agent and AWS STS, then uses a role session for S3, a certificate for mutual TLS with a ledger pod, a JWT naming the workload for a SaaS API, and a JWT naming its IAM role for Google Cloud](diagrams/keyless-workload-identity.drawio.svg)

## The problem

Inside AWS, pods stopped using stored keys years ago. Outside AWS, they often still do. A Google service account key or a SaaS API key sits in Secrets Manager, gets copied into a pod, and works from anywhere until someone rotates it. If it leaks, nothing in the key says which workload it was meant for.

## Options

| Option | Stored secret | Tells workloads apart | Reaches another cloud | What you run |
|---|---|---|---|---|
| API keys in a secret store | Yes | Only if each has its own key | Yes | Rotation for every key |
| IAM outbound identity federation | No | By IAM role | Yes | Nothing |
| IAM agent and workload identity (preview) | No | Yes, by SPIFFE ID | [Not directly](#the-catch-two-kinds-of-token) | Nothing, plus AWS Private CA for certificates |
| SPIRE on your own servers | No | Yes, by SPIFFE ID | Yes, where the other cloud accepts its tokens | SPIRE servers and agents |

This design combines the second and third options. **Choose it when** your workloads run on EKS, call services outside AWS, and you need to know which workload made each call. If you only need to reach another cloud, outbound federation alone is simpler and is not in preview. If one identity must work in every cloud today, look at SPIRE.

## How it works

1. **EKS vouches for the pod.** The EKS Pod Identity Agent passes on facts the pod cannot change, such as its cluster, namespace and service account. AWS STS checks them against a template and adds a name, the SPIFFE ID, to the pod's role session: `spiffe://corp.example.com/111122223333/eu-central-1/eks/prod/ns/payments/sa/checkout-sa`.
2. **AWS services** see that name on every call. The AWS SDK needs no change.
3. **Other pods** check it with mutual TLS. Each side presents an X.509 certificate that carries its SPIFFE ID. Envoy or Istio sidecars can handle this for the application.
4. **SaaS and your own APIs** receive a short-lived JWT whose subject is the SPIFFE ID. They verify it with the provider's public keys.
5. **Google Cloud** receives a different JWT whose subject is the pod's IAM role. Workload Identity Federation swaps it for a short-lived Google token.
6. **CloudTrail** records which workload called AWS, even when several share a role.

## The catch: two kinds of token

It would be neater to use one token everywhere. AWS documentation says that federating the new workload identity directly into another cloud provider's identity system is **not currently supported**. IAM outbound identity federation does support other clouds, so the Google path uses that.

| | Workload token (JWT-SVID) | Outbound federation token |
|---|---|---|
| **Use it for** | SaaS, your own APIs, SPIFFE-aware services | Google Cloud and other clouds |
| **Subject** | The SPIFFE ID of the workload | The ARN of the IAM role |
| **Issuer** | Your workload identity provider | Your AWS account |
| **How to request it** | `GetWebIdentityToken` with token type `JWT_SVID` | `GetWebIdentityToken`, after turning the feature on for the account |

**Give each workload its own IAM role.** Then the role ARN and the SPIFFE ID point to the same workload, and the two tokens mean the same thing. If workloads share a role, Google Cloud cannot tell them apart.

## What the policies look like

**S3 bucket policy.** Match the subject and the issuer together, because a SPIFFE ID is unique only within its provider.

```json
{
  "Effect": "Allow",
  "Principal": { "AWS": "arn:aws:iam::111122223333:role/checkout" },
  "Action": "s3:GetObject",
  "Resource": "arn:aws:s3:::amzn-s3-demo-bucket/*",
  "Condition": {
    "StringEquals": {
      "aws:OriginIdentity/Subject": "spiffe://corp.example.com/111122223333/eu-central-1/eks/prod/ns/payments/sa/checkout-sa",
      "aws:OriginIdentity/Issuer": "arn:aws:iam::111122223333:workload-identity-provider/corp"
    }
  }
}
```

An `Allow` like this does not restrict callers that already have access through their own role policies in the same account. Keep those policies narrow, or add a matching `Deny`.

**Requesting the token for Google Cloud.** The audience names one workload identity pool provider, so the token is no use anywhere else.

```bash
aws sts get-web-identity-token \
  --signing-algorithm RS256 \
  --audience "https://iam.googleapis.com/projects/PROJECT_NUMBER/locations/global/workloadIdentityPools/POOL_ID/providers/PROVIDER_ID" \
  --duration-seconds 300
```

**Google Cloud attribute condition.** Trust one role, not the whole AWS account.

```
assertion.sub == "arn:aws:iam::111122223333:role/checkout"
```

Limit the role too. The `sts:IdentityTokenAudience`, `sts:SigningAlgorithm` and `sts:DurationSeconds` condition keys control which tokens it may request.

## Watch out for

- **Choose RS256 for other clouds.** AWS signs with RS256 or ES384. Google accepts RS256 or ES256, and Microsoft Entra ID officially supports only RS256.
- **Google limits the subject to 127 characters.** Long role names and paths can exceed it.
- **Entra ID has no wildcards.** The subject must match exactly, and each application can have at most 20 federated credentials.
- **Some services accept a token only once.** The Pod Identity Agent caches workload tokens for up to an hour. For services such as Okta that reject a repeated token, request a new one through the AWS SDK each time.
- **Give every workload its own service account.** The default templates build the name from it, so pods that share one also share an identity.
- **The container image is not checked.** Anyone who can run a pod under the service account gets its identity. Control that with RBAC and an admission policy.
- **No cross-account role assumption.** The workload identity path cannot assume a role in another account yet.
- **Not everything on EKS is supported.** Istio ambient mode, Nitro Sandboxes and Amazon Linux 2 nodes are not. Pod Identity itself does not run on Fargate.
- **Recreate pods after turning it on.** Existing pods keep their old credentials.
- **Nodes need preparation.** Use Pod Identity Agent `v1.5.0-eksbuild.3` or later, allow `sts:GetTrustBundles` on the node role, and set the metadata service hop limit to 1.
- **Certificates cannot be revoked.** They last 12 hours by default. Request less if that is too long.
- **Short-lived is not harmless.** Malicious code in the pod can request tokens just as the app does. Pair this design with [per-pod egress control](../../multi-account/egress-control/README.md), so a stolen token has nowhere to go.

## The private link is optional

Identity and network path are separate decisions. The token exchange works over the internet with TLS. Add AWS Interconnect - multicloud when the data itself must stay off the internet or needs steady bandwidth.

- It connects specific Region pairs. Frankfurt, London and Stockholm are the European ones for Google Cloud; Ireland is not on the list.
- It attaches to a Direct Connect gateway on the AWS side and a Cloud Router on the Google side.
- Google's token and data APIs are public endpoints by default. They use the private link only if you also set up private access to Google APIs.

## Prove these first

1. **Both tokens from one pod.** Check that a role session carrying a workload identity can also request the outbound federation token. The documentation describes each path but does not show them together.
2. **The Google exchange.** Check that a token signed with RS256, with the role ARN as its subject, is accepted by a workload identity pool.
3. **A second workload fails.** Run another pod with its own role and confirm that S3, the SaaS API and Google Cloud all refuse it. This is the test that matters most.
4. **Expiry and recovery.** Keep a pod running past the lifetime of every credential and confirm that nothing breaks.
5. **Matching the logs.** Follow one request through CloudTrail and Google Cloud audit logs, and check that you can link them.

## Cost

- **Workload identity:** no extra charge during the preview.
- **AWS Private CA:** a monthly charge per certificate authority plus a charge per certificate. Skip it if you do not need mutual TLS. Restarting the Pod Identity Agent can issue certificates again. See [AWS Private CA pricing](https://aws.amazon.com/private-ca/pricing/).
- **Interconnect:** priced by bandwidth and distance, with one free 500 Mbps local connection per Region for each cloud provider that is generally available. Google charges for its side separately.

## Further reading

- [Workload identity in Amazon EKS, including limitations](https://docs.aws.amazon.com/eks/latest/userguide/pod-identity-workload-identity.html)
- [Agent and workload identity in IAM](https://docs.aws.amazon.com/IAM/latest/UserGuide/agent-workload-identity.html)
- [Federating AWS identities to external services](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_outbound.html)
- [Google Cloud Workload Identity Federation with other providers](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-other-providers)
- [Microsoft Entra federation considerations](https://learn.microsoft.com/en-us/entra/workload-id/workload-identity-federation-considerations)
- [AWS Interconnect - multicloud Regions](https://docs.aws.amazon.com/interconnect/latest/userguide/region-availability.html)
