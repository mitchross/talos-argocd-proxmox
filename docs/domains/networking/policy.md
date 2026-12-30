# Cilium network policy boundaries

Which connections can a pod open? Check its namespace first.
Cilium applies different rules to ordinary pods and to agents that can run commands.
Egress means traffic leaving a pod. Ingress means traffic arriving at it.

![The shared Cilium policy allows cluster traffic, public IPv4 and specific LAN exceptions. It grants no general LAN access.](../../assets/figures/shared-egress.svg)
![The shared policy excludes artex. Its baseline allows cluster.local DNS lookups. App rules must allow additional flows.](../../assets/figures/namespace-egress.svg)

[Look up a port](#private-network-exceptions) · [Check a connection](#verify-a-change) · [Trace a packet](topology.md)

## What the shared policy allows

The [shared Cilium NetworkPolicy](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/networking/cilium/policies/block-lan-access.yaml)
is a `CiliumClusterwideNetworkPolicy` named `default-deny-lan-egress`.
It selects Cilium endpoints outside [artex](#the-artex-namespace) and [pi-roam](#the-pi-roam-namespace).
It does not isolate apps from each other. Assess host-network pods and host firewall rules separately.

| Direction | Allowed by the shared policy |
| --- | --- |
| Ingress | `cluster`, `host`, and `world` entities |
| Egress to public IPv4 | `0.0.0.0/0` except RFC1918 ranges |
| Egress to cluster | `cluster`, `host`, and `kube-apiserver` entities |
| Egress to LoadBalancer pool | All ports in `192.168.10.32/27` |
| Other private destinations | Only if another applicable allow or exception permits them |

A compromised app that is exposed to the internet can therefore reach other cluster
endpoints and the shared storage exceptions.

Cloudflare Tunnel carries public requests to the external Gateway. Cloudflare Access
is not configured, so each app does its own authentication. Private routes use the
internal Gateway and Technitium DNS. See [Split DNS with Technitium](technitium-vanillax-me-migration.md).

## Private-network exceptions

These are the grants in the shared policy. They are not a list of all effective
access, because other policies can add more.

| Destination | Allowed ports | Purpose |
| --- | --- | --- |
| TrueNAS `192.168.10.133` | TCP 443, 2049, 111, 445, 9000, 30292, 30293; UDP 111 | CSI API, NFS, SMB, RustFS |
| Wyze Bridge `192.168.10.46` | TCP 8554 | Frigate RTSP |
| Threadripper Proxmox `192.168.10.14` | TCP 8006 | Proxmox API |
| Solar monitor `192.168.10.174` | TCP 8080, 9812 | Solar metrics |
| IoT subnet `192.168.101.0/24` | TCP 80, 443 | Smart-plug control |
| LoadBalancer pool `192.168.10.32/27` | All | Service external IP access |

A separate policy, `gateway-egress-technitium-ui`, lets only the gateway envoy
(`reserved:ingress`) reach the Pi `192.168.10.15` on TCP 5380. This serves the
`technitium.vanillax.me` route.

Two limits apply to this table:

- The LoadBalancer exception overlaps the Wyze address. The separate 8554 grant does
  not restrict that address to port 8554 while the broader subnet grant applies.
- The router `192.168.10.1` has no explicit allow. A failed ICMP probe does not prove
  that the policy denies every TCP path.

## Allow policies add together

Allow policies combine. A namespace NetworkPolicy that lists only DNS and an
inference backend cannot remove the internet or cluster access that the shared
policy grants.

Cilium explicit deny rules take precedence over allows. A broad deny can also block
required DNS, API, gateway, backup, or storage traffic. See
[Kubernetes policy semantics](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
and [Cilium deny policies](https://docs.cilium.io/en/stable/security/policy/language/#deny-policies).

Per-namespace isolation is opt-in. An opted-in namespace is excluded from the shared
allow, then declares its actual ingress and egress dependencies.

### The artex namespace

`artex` is the first opted-in namespace. ARTEX runs agent commands that a prompt can
steer, so the shared policy's broad allows must not apply to it.

- `default-deny-lan-egress` selects `k8s:io.kubernetes.pod.namespace NotIn [artex, pi-roam]`.
  `NotIn` also matches endpoints that have no namespace label, such as the gateway
  envoy (`reserved:ingress`), so every other endpoint keeps the shared policy.
- `artex-namespace-baseline`
  ([`artex-namespace-baseline.yaml`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/networking/cilium/policies/artex-namespace-baseline.yaml))
  selects only that namespace. It sets default deny for ingress and egress and allows
  only DNS to kube-dns, for names under `cluster.local`. Cilium's DNS proxy answers
  `REFUSED` for any other name, so artex pods cannot resolve LAN or internet hosts
  through kube-dns. The pattern is `**.cluster.local`: in Cilium a
  single `*` matches one label only, so `*.cluster.local` would refuse service names.
- The app adds its own CiliumNetworkPolicies for each flow. Kubelet probes are
  allowed without a rule, because Cilium's `allow-localhost` default is `always` on
  Kubernetes.
- The `ingress` entity is every gateway envoy, internal and external. Policy cannot
  tell them apart; the HTTPRoute's parent Gateway decides which one serves the app.

`scripts/tests/test_artex_network_isolation.py` checks that each endpoint falls under
exactly one policy side.

**Order matters.** The two policies are separate objects, and Cilium applies each one
as soon as it syncs. An artex pod that the shared policy no longer selects, while
`artex-namespace-baseline` is missing, has no policy at all and so allows all traffic.

- Merge and sync both policies before any artex workload exists. Confirm
  `kubectl get ccnp artex-namespace-baseline` returns it before you deploy the app.
- Never delete or rename `artex-namespace-baseline` while artex pods run. To roll back,
  remove the artex app first, then revert the two policies together.

Then check them as described below.

### The pi-roam namespace

Pi Roam runs agent commands with no sandbox, so `pi-roam` is opted out the same way.
`pi-roam-namespace-baseline` sets default deny both ways and allows only DNS to
kube-dns. Pi Roam can ask DNS about public names. The app policy also permits public HTTPS and Bifrost.
A DNS answer alone grants no connection to a private LAN address.

The same order applies: sync the baseline before any pi-roam pod exists, and remove
the app before you revert the baseline.

## Verify a change

Make policy changes through Git. From the operator workstation, inspect the current
policy and endpoint state:

```bash
kubectl get ciliumclusterwidenetworkpolicy
kubectl get ciliumnetworkpolicy,networkpolicy -A
kubectl -n kube-system get pods -l k8s-app=cilium
```

For an existing test pod with Hubble access configured:

```bash
hubble observe --pod <namespace>/<pod> --verdict DROPPED
```

Test each required connection and one TCP destination that the policy must deny,
from the selected endpoint. Use the policy verdicts to tell a denial apart from a
missing route, a DNS failure, a refused connection, or an unavailable server. A
policy object that exists does not prove that it selected the intended endpoint.

## Roll back

If a change breaks required traffic, revert that policy commit. Verify that the
original flows recover.

Keep the Cilium VXLAN configuration that the shed media bridge needs. Transport and
policy are separate controls. [Network topology](topology.md) owns the physical
network and the tunnel.
