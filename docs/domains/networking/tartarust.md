# TartaRUST L7 bouncer and pit router

This page explains how TartaRUST filters public `redlib` traffic, how operators manage rules from the LAN console, and how to verify the service before cutting over live traffic. It describes the staged deployment (`my-apps/personal-projects/tartarust` and `redlib-sfw`), with the `redlib` Anubis `TARGET` cutover held in a separate pull request.

![How TartaRUST filters redlib traffic and isolates operator controls](../../assets/tartarust-architecture.svg)

## Request path and blast radius

TartaRUST sits behind `redlib`'s Anubis pod on port `8080`. It reads `CF-Connecting-IP`, `CF-IPCity`, `CF-IPCountry`, `Accept-Language`, `User-Agent`, the Anubis cookie hash, and an optional HMAC-signed sticky cookie. It evaluates rules in memory using `ArcSwap` and proxies matching visitors to a configured pit (`redlib-sfw` or future honeypots) or returns a local ban response.

Only `redlib` routes through TartaRUST. The Nginx `analytics-injector` stays unchanged in front of `gateway-external`, and all other public apps continue to route straight from `gateway-external` to their pods.

## State, high availability, and per-pod visibility

TartaRUST runs two replicas with `RollingUpdate` (`maxUnavailable: 0`), a `PodDisruptionBudget`, zone topology spread, and a 5-second `preStop` sleep. On shutdown, open SSE streams close immediately so rollouts finish without hanging.

Rules live in an unmanaged Kubernetes Secret (`tartarust/tartarust-rules`) that Argo CD does not own. No visitor IPs, cities, or notes enter Git. Each write performs a serialized `GET`, applies the mutation, validates pit names against `hosts.yaml`, and sends a `PUT` with `metadata.resourceVersion` (retrying on `409 Conflict`). Both replicas watch that Secret and swap the compiled policy in memory. If the Secret contains an invalid rule at startup, TartaRUST logs an error and skips only that rule while keeping valid rules active. If the Secret JSON itself cannot be parsed, it boots with an empty policy instead of crash-looping.

The 2,000-event ring buffer, SSE live feed, and per-rule hit counts are local to each replica. Because the `tartarust` Service load-balances across two pods, the console displays the serving pod name in the header so operators know which replica's buffer they are viewing.

## Authentication and network boundary

Port `8080` serves proxy traffic only and never exposes admin endpoints. Port `8081` serves the Web Console (`/`), Kubernetes health probes (`/healthz`, `/readyz`), Prometheus metrics (`/metrics`), and the JSON/SSE API (`/api/*`).

Every `/api/*` endpoint requires `Authorization: Bearer <token>` checked in constant time against `TARTARUST_WRITE_TOKEN` (synced from 1Password item `tartarust`, field `write_token`, via `ExternalSecret`). The console stores the entered token in JavaScript memory only and clears it on page reload. Hermes receives the same token through `my-apps/development/hermes/externalsecret.yaml`.

App-layer Bearer authentication protects `/api/*`. `my-apps/personal-projects/tartarust/networkpolicy.yaml` documents the intended namespace ingress boundaries.

## Prerequisites

1. Verify 1Password item `tartarust` in vault `homelab-prod` has both `hmac_key` and `write_token` fields (64 hex chars each from `openssl rand -hex 32`).
2. Confirm both `tartarust` pods and the `redlib-sfw` pod are `Ready`:

```bash
kubectl get pods -n tartarust
kubectl get pods -n redlib -l app.kubernetes.io/name=redlib-sfw
```

Expected result: two `tartarust` pods `1/1 Running` and one `redlib-sfw` pod `1/1 Running`.

## Verify before flipping Anubis TARGET

Run these read-only checks before merging the separate Anubis cutover pull request.

1. Port-forward the TartaRUST data plane and verify `Host: redlib.vanillax.me` proxies to `redlib`:

```bash
kubectl -n tartarust port-forward svc/tartarust 18080:8080
```

In a second terminal:

```bash
curl -fsSI -H "Host: redlib.vanillax.me" http://127.0.0.1:18080/
```

Expected result: `HTTP/1.1 200 OK` from the `redlib` backend.

2. Confirm `redlib`'s Anubis forwards the original `Host: redlib.vanillax.me` header to its `TARGET` upstream (required because `hosts.yaml` routes by `Host`). Check `anubis-deployment.yaml` and Anubis logs or a temporary test header before flipping `TARGET`.

3. Verify Bearer auth on port `8081`:

```bash
kubectl -n tartarust port-forward svc/tartarust 18081:8081
```

In a second terminal:

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:18081/api/rules
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:18081/healthz
```

Expected result: `401` on `/api/rules` without a token and `200` on `/healthz`.

## Cutover and rollback

The Anubis `TARGET` change lives in its own one-line pull request (`my-apps/media/redlib/anubis-deployment.yaml`).

To roll back after cutover, revert that single pull request so `TARGET` returns to `http://redlib.redlib.svc.cluster.local:8080`. Argo CD reconciles Anubis back to direct `redlib` routing while leaving TartaRUST and `tartarust-rules` intact for inspection.

## Source of truth

| Component | Path |
|---|---|
| TartaRUST deployment and RBAC | `my-apps/personal-projects/tartarust/` |
| `redlib-sfw` pit backend | `my-apps/media/redlib/sfw-deployment.yaml` |
| `redlib` Anubis upstream target | `my-apps/media/redlib/anubis-deployment.yaml` |
| Cluster-wide Cilium policy | `infrastructure/networking/cilium/policies/block-lan-access.yaml` |
| Hermes secret wiring | `my-apps/development/hermes/externalsecret.yaml` |
