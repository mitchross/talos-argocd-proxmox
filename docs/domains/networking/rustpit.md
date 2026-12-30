# How rustpit routes Redlib requests { #rustpit-l7-bouncer-and-pit-router }

Why does Redlib show different pages at home and on the internet?
The private route opens Redlib directly. On the public route, rustpit checks each request against visitor rules.

![The private Redlib route sends requests from the internal DMZ Gateway directly to redlib.](../../assets/figures/redlib-private.svg)
![The external Gateway sends Redlib requests through rustpit-gate. The default backend is redlib-sfw.](../../assets/figures/redlib-public.svg)

[Verify the Redlib route](#verify-the-redlib-route) · [Back up the rules](#rules-backup-and-restore) · [Check split DNS](technitium-vanillax-me-migration.md)

## Which requests pass through rustpit? { #request-path-and-blast-radius }

The [Redlib routes](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/media/redlib/httproute.yaml) select a backend for each Gateway.
On the public path, Cloudflare challenges visitors. The Nginx `analytics-injector` runs before `gateway-external`.
The Gateway sends requests to `rustpit-gate` on port `8080`. The gate forwards requests to a `rustpit` pod.

The pod reads `CF-Connecting-IP`, `CF-IPCity`, `CF-IPCountry`, `Accept-Language`, `User-Agent` and an optional HMAC-signed sticky cookie.
It checks rules in memory using `ArcSwap`. A rule can select a backend, called a pit, or return a local response.

<details markdown="1">
<summary>See the complete request path and operator controls</summary>

![The external Gateway sends public Redlib requests through rustpit-gate. The private Redlib route bypasses rustpit.](../../assets/rustpit-architecture.svg){ .wide-diagram }

[Open the full-size diagram](../../assets/rustpit-architecture.svg).
The console address `tartarust.vanillax.me` redirects to `rustpit.vanillax.me`.

</details>

## Public visitors get SFW

`hosts.yaml` sets `default` to `redlib-sfw`, so a public visitor gets the SFW redlib unless a rule sends that visitor to the decoy or bans them. Normal `redlib` has no public route.

LAN and Tailscale clients reach normal `redlib` through the `redlib-internal` route on `gateway-internal-dmz` (`my-apps/media/redlib/httproute.yaml`). Technitium answers `redlib.vanillax.me` with that gateway for those clients, pods included. That path skips Cloudflare, the Umami injector, Anubis and rustpit.

Technitium overrides only the `A` record. A client with IPv6 internet access, for example a phone on a mobile network with Tailscale, can use Cloudflare's `AAAA` answer. That client gets the public SFW site.

The `fail_safe` pit, which `hosts.yaml` sets to `sfw` (`redlib-sfw`), keeps the result the same when no rule is active or no `rustpit` pod answers. Needs rustpit `v0.1.10` or later.

A `route:sfw` rule now gives the same pages as no rule. Use `ban` to block a visitor, or `route:decoy` to send the visitor to the decoy pit.

### The endless challenge and flag words

Two controls apply to visitors who match a rule.

- A `challenge` rule answers every page with a fake browser check and captcha that never pass. Pick "Endless fake challenge" in the Pit dialog. Check both deployments before enabling it. Versions before `0.1.15` ignore the rule.
- `flag-words.txt` (in the `rustpit-hosts` ConfigMap, read through `RUSTPIT_FLAG_WORDS_FILE`) lists words and phrases. rustpit checks the request path and each query value, such as a search, of a caught visitor only, and shows hits as red tags in the Visitors tab. It never acts on a hit. Add your own terms at the top of the file. A change rolls the pods.

### The decoy pit

`hosts.yaml` maps the `decoy` pit to `redlib-decoy` (`my-apps/media/redlib/decoy`). A `route:decoy` rule sends a visitor there. No rule uses the pit until an operator adds one in the console.

- `redlib-decoy` runs the redlib image with `REDLIB_DECOY=on`. It looks like `redlib-sfw` but serves mock PG text posts from a corpus inside the image. Needs redlib `2.3.19` or later.
- It makes no request to Reddit. The `redlib-decoy-deny-egress` policy also denies all egress from its pods.
- Only the communities in the corpus exist. Other community names look banned, private or missing. Media paths return `404`.
- Every response has `X-Robots-Tag: noindex, nofollow`.
- When no `redlib-decoy` pod accepts a connection, rustpit returns `502` to the pitted visitor. A timeout returns `504`. It does not fall back to `redlib-sfw`.
- Add a `route:decoy` rule only after both `rustpit` pods run the new `hosts.yaml` and `redlib-decoy` has ready pods.

Check the decoy backend. The port-forward skips rustpit, so it does not test the pit route:

```bash
kubectl -n redlib get pods -l app.kubernetes.io/name=redlib-decoy
kubectl -n redlib port-forward svc/redlib-decoy 18080:8080
# Expected: 200 and mock posts. r/pics is not in the corpus, so it returns 404.
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18080/r/popular
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18080/r/pics
```

To test the pit route, add a `route:decoy` rule for your own visitor ID in the console, then open `redlib.vanillax.me` on the public path. Remove the rule after the test.

| Condition | Who decides | Result |
|---|---|---|
| A `rustpit` pod answers and a rule is active | The rules | `redlib-sfw`, a pit, the endless challenge, or a ban |
| A `rustpit` pod answers with zero active rules | The `rustpit` pod | `redlib-sfw` for every visitor. `RustpitNoRulesLoaded` fires |
| No `rustpit` pod accepts a connection | The gate | `redlib-sfw` for every visitor. `RustpitGateFailSafe` fires |

The gate is the `rustpit-gate` Deployment: two pods of the same image with `RUSTPIT_MODE=gate`. Redlib uses a cross-namespace HTTPRoute. Kiwix reaches the same gate through Anubis.

- The gate sends each request to `http://rustpit.rustpit.svc.cluster.local:8080` and returns the answer unchanged.
- When it cannot connect within 1 second, it sends the same request to `redlib-sfw`. A `GET` or `HEAD` also goes to `redlib-sfw` when the connection breaks before an answer.
- The gate holds no rules, no visitor table and no Secret, and it does not call the Kubernetes API. Its pods have no ServiceAccount token.
- It does not fail over on a slow `rustpit` pod (60-second timeout, then `504`), on a `5xx` answer, or for a request body over 64 KiB.
- During an outage no rule applies. A banned visitor gets `redlib-sfw`, not the ban.
- Zero active rules means the whole policy, not one host. A policy where every rule is disabled or expired also triggers it.

Check which path serves traffic:

```bash
kubectl -n rustpit get pods -l app.kubernetes.io/name=rustpit-gate
kubectl -n prometheus-stack exec sts/prometheus-kube-prometheus-stack-prometheus -c prometheus -- \
  promtool query instant http://localhost:9090 'sum by (action) (rate(rustpit_requests_total{namespace="rustpit"}[5m]))'
```

Expected result: two gate pods `1/1 Running`, and no rate for `gate_fail_safe`, `gate_error` or `fail_safe`. A rate for `gate_fail_safe` or `fail_safe` means no rule applies: visitors get `redlib-sfw`, and a banned visitor is not banned. `gate_pass` has a rate whenever redlib has public traffic.

Check which redlib each side gets. On the LAN the name resolves to the internal gateway, so the second command resolves it over DNS-over-HTTPS to take the public path:

```bash
# LAN and Tailscale: normal redlib. The settings page offers the NSFW switch.
curl -s https://redlib.vanillax.me/settings | grep -c -e '<title>Redlib Settings' -e 'name="show_nsfw"'
# Public path: Cloudflare, the injector, the external gateway, rustpit, then redlib-sfw.
curl -s --doh-url https://1.1.1.1/dns-query https://redlib.vanillax.me/settings | grep -c -e '<title>Redlib Settings' -e 'name="show_nsfw"'
```

Expected result: `3` for the first command and `1` for the second. `0` means no redlib settings page answered, for example a Cloudflare challenge or an error page.

## State, high availability, and per-pod visibility

rustpit runs two replicas with `RollingUpdate` (`maxUnavailable: 0`), a `PodDisruptionBudget`, zone topology spread, and a 5-second `preStop` sleep. On shutdown, open SSE streams close immediately so rollouts finish without hanging.

Rules live in an unmanaged Kubernetes Secret (`rustpit/rustpit-rules`) that Argo CD does not own. No visitor IPs, cities, or notes enter Git. Each write performs a serialized `GET`, applies the mutation, validates pit names against `hosts.yaml`, and sends a `PUT` with `metadata.resourceVersion` (retrying on `409 Conflict`). Both replicas watch that Secret and swap the compiled policy in memory. If the Secret contains an invalid rule at startup, rustpit logs an error and skips only that rule while keeping valid rules active. If the Secret JSON itself cannot be parsed, it boots with an empty policy instead of crash-looping.

The namespace is Argo CD-owned, so a cluster rebuild or removing the app folder deletes `rustpit-rules`. A backup copy lives in 1Password; see [Rules backup and restore](#rules-backup-and-restore).

Each replica keeps a 2,000-event ring buffer and an SSE live feed. The console header names the serving pod.

### Persistent rule hits

**Pitted** and **Rules** combine saved counts with live increments from both bouncers. A hit is one matched request, including assets.
Shared rules count all matching visitors. The database stores rule IDs, random process IDs and cumulative counts.
The 24-hour visitor lists and masked search counts still use memory.

The `rustpit` database shares the Umami PostgreSQL server. Its `rustpit_stats` login is separate from the read-only audit login.
For a fresh installation, create the database and apply [the Rustpit schema](https://gitea.vanillax.me/vanillax/rustpit/src/branch/main/docs/rule-hits.sql) as its owner.
Grant `rustpit_stats` only database `CONNECT`, schema `USAGE` and `SELECT, INSERT, UPDATE (hits)` on `public.rule_hits`.
Store its random hex password in the `stats_db_password` field of the `rustpit` item in `homelab-prod` before sync.
The `rustpit-stats` ExternalSecret builds the URL before rollout. Only the bouncers read it.

Check **Pitted** for **Saved across restarts**. **In memory only** means the URL was absent at startup.
**Sync pending** means the worker has yet to connect or lost database access. It retries failed syncs every five seconds.
Routing continues during an outage. A crash or shutdown before a successful sync can lose pending hits.

## Visitor IDs and Umami

From `v0.1.3`, rustpit gives every browser a visitor ID so one person can be followed across IP changes.

- Each page load without a valid cookie gets `_v=1.<id>.<mac>` (HttpOnly, Secure, 365 days, signed with the HMAC key). The ID is 8 base32 characters.
- Page responses also carry the ID in an `x-visitor-id` header. The `analytics-injector` copies it into the Umami script tag as `data-distinct-id` and strips the header, so the browser never sees it.
- Rules can match `visitor_ids`. A match lasts until the visitor clears cookies.
- The console's **Visitors** tab lists one row per visitor (page views only) with **Pit** and **Release**. `https://rustpit.vanillax.me/?visitor=<id>` opens that visitor ready to pit.
- Umami shows a **Pit** link beside each session's Distinct ID (`DISTINCT_ID_LINK_URL` and `DISTINCT_ID_LINK_LABEL` in `my-apps/development-infra/umami/app/deployment.yaml`).

| Variable | Default | Meaning |
|---|---|---|
| `RUSTPIT_VISITOR_COOKIE_NAME` | `_v` | Visitor cookie name |
| `RUSTPIT_VISITOR_HEADER` | `x-visitor-id` | Response header the injector reads |
| `RUSTPIT_VISITOR_CAPACITY` | `5000` | Visitor rows kept per pod |
| `RUSTPIT_UMAMI_URL` | unset | Link shown per visitor; `{id}` becomes the visitor ID |

Visitor rows, like the live feed, are per pod.

### Stats tab

The console's **Stats** tab charts page views per minute by outcome, cookie and host from Prometheus (`rustpit_pages_total`). It also shows unique visitors per hour and the top visitors, prefixes, paths and fingerprints from pod RAM, merged across pods. The RAM data covers 24 hours and resets when a pod restarts. `RUSTPIT_PROMETHEUS_URL` points at `kube-prometheus-stack-prometheus`. `allow-rustpit-to-prometheus` in `monitoring/metrics/prometheus-stack/network-policy.yaml` lets the bouncer pods reach port 9090.

### Abuse tab

**Scan now** checks visitors with recorded visits first. Bifrost routes the page history to the local model. The operator decides whether to pit a visitor.
**Umami** opens the original scan window. **Replay** opens the latest recorded visit for that visitor.

The final two grants below enable replay priority and links for an existing audit role. They exclude recording contents.
Without them, scans still check page histories and show **Replay priority unavailable**.

It reads Umami's Postgres as `rustpit_audit`, a role that can read only the columns it needs. The password is `audit_db_password` in the 1Password item `rustpit`. Make it hex (`openssl rand -hex 32`), because it goes into a URL unescaped. The role lives in the database, not in Git. Create it once, and again after a restore that lost it:

```bash
PW=$(kubectl -n rustpit get secret rustpit-audit -o jsonpath='{.data.RUSTPIT_AUDIT_DB_PASSWORD}' | base64 -d)
kubectl -n umami exec -i deploy/umami-postgres-19 -- psql -U umami -d umami -v ON_ERROR_STOP=1 -v pw="$PW" <<'SQL'
CREATE ROLE rustpit_audit LOGIN PASSWORD :'pw';
GRANT CONNECT ON DATABASE umami TO rustpit_audit;
GRANT USAGE ON SCHEMA public TO rustpit_audit;
GRANT SELECT (website_id, domain, deleted_at) ON website TO rustpit_audit;
GRANT SELECT (session_id, distinct_id) ON session TO rustpit_audit;
GRANT SELECT (website_id, session_id, created_at, url_path, url_query, event_type) ON website_event TO rustpit_audit;
GRANT SELECT (visit_id) ON public.website_event TO rustpit_audit;
GRANT SELECT (website_id, session_id, visit_id, created_at, has_interaction)
    ON public.session_replay TO rustpit_audit;
SQL
```

Without the 1Password field or the role, rustpit still runs; only an audit run fails. The `rustpit-audit` ExternalSecret then shows a sync error. The secret syncs in wave 1, after the pods start, so the pods read it only on their next start. After the first sync, run `kubectl -n rustpit rollout restart deploy/rustpit` once.

## Authentication and network boundary

Port `8080` serves proxy traffic only and never exposes admin endpoints. Port `8081` serves the LAN-only Web Console (`/`, routed via `gateway-internal-technitium`), Kubernetes health probes (`/healthz`, `/readyz`), Prometheus metrics (`/metrics`), and the JSON/SSE API (`/api/*`).

From `v0.1.9`, `deployment.yaml` sets `RUSTPIT_WRITE_TOKEN` (1Password item `rustpit`, field `write_token`). Every `/api/*` endpoint needs `Authorization: Bearer <token>` or the console's session cookie. `/healthz`, `/readyz` and `/metrics` need neither.

- **Console:** it asks for the token once per browser. rustpit then sets the cookie `rustpit_admin` (HttpOnly, Secure, `SameSite=Strict`, 365 days). `POST /api/session` sets it and needs the Bearer token. **Clear** in the token dialog (`DELETE /api/session`) signs that browser out and needs no token. A new `write_token` or `hmac_key` signs every browser out.
- **Hermes and scripts:** send the Bearer header. Hermes has the token as `RUSTPIT_WRITE_TOKEN` (`my-apps/ai/hermes/externalsecret.yaml`).

`my-apps/personal-projects/rustpit/networkpolicy.yaml` defines the namespace ingress boundaries.

From `v0.1.8`, console requests that come through the gateway are also checked against `RUSTPIT_ADMIN_ALLOW_CIDRS`. rustpit reads the last `X-Forwarded-For` entry, which the gateway writes, and answers `Forbidden` (403) to an address outside the list. The list holds the wired LAN `192.168.10.0/24` ([topology](topology.md)), the Wi-Fi LAN `192.168.100.0/24` and Tailscale's `100.64.0.0/10`. Every device on those ranges that reaches the gateway can open the console page; the API still needs the token. On `192.168.10.0/24` that includes the nodes, Proxmox hosts, TrueNAS and its apps, the Pi and the iLO. The Tailscale subnet router is the Tailscale app on TrueNAS (`192.168.10.133`). It normally SNATs clients to that address, so Tailscale users usually arrive as `192.168.10.133`, not `100.x`. Ordinary pods calling through the gateway arrive with pod addresses and are refused. Prefer whole ranges over single hosts, because a `/32` breaks when that machine's address changes. A `Forbidden` can also be an intended denial, so check the caller before widening the list.

Requests without `X-Forwarded-For` skip the allow-list check. `networkpolicy-deny.yaml` limits which pods can make them, but its selectors do not match host-network traffic from a node, and the `rustpit`, `hermes` and `prometheus-stack` callers it allows also reach the console directly. `RUSTPIT_WRITE_TOKEN` is the control that does not depend on the caller's address: those callers get `401` without it.

## Rules backup and restore

The PushSecret `rustpit-rules-backup` (`my-apps/personal-projects/rustpit/pushsecret.yaml`) copies the Secret key `rules.json` to the 1Password item `rustpit-rules`, field `rules_json`, in vault `homelab-prod`. It runs every hour, because External Secrets does not watch the source Secret, so a rule edit reaches 1Password within an hour. It reads the Secret and never writes it. With `deletionPolicy: None`, deleting the Secret, the PushSecret, or the namespace leaves the 1Password item in place.

Restoring is a manual step. An ExternalSecret writing `rustpit-rules` would fight rustpit: its first sync replaces the live rules with the 1Password copy (up to an hour old), and it does that again whenever Argo CD recreates the ExternalSecret. `kubectl create` refuses to overwrite a Secret that already exists.

After a cluster rebuild or app reinstall, follow these steps in order:

1. Argo CD recreates the namespace and rustpit starts with no rules. `RustpitNoRulesLoaded` fires. rustpit creates the Secret only on its first rule write, so the PushSecret reports `Errored` (source Secret not found; Argo CD shows it `Degraded`) and pushes nothing. The 1Password copy stays intact.
2. Do not add or edit rules in the console yet. A console write creates the Secret, and the next push replaces the 1Password copy with it.
3. From a workstation signed in to `op`, with `jq` installed, restore the Secret. The chain stops before `kubectl` if the read fails or the document has no rules, so a failed read never creates an empty Secret that the next push would copy over the backup. The command keeps the rules in a shell variable and pipes them to Kubernetes.

    ```bash
    set -o pipefail
    rules="$(op read --no-newline "op://homelab-prod/rustpit-rules/rules_json")" &&
      printf '%s' "$rules" | jq -e '.rules | length > 0' >/dev/null &&
      printf '%s' "$rules" | kubectl -n rustpit create secret generic rustpit-rules \
        --from-file=rules.json=/dev/stdin &&
      kubectl -n rustpit label secret rustpit-rules \
        app.kubernetes.io/name=rustpit app.kubernetes.io/component=rules-state
    unset rules
    ```

    Expected result: `secret/rustpit-rules created` and `secret/rustpit-rules labeled`. Both pods pick the Secret up through their watch, and `RustpitNoRulesLoaded` resolves within 5 minutes. No output after the `op` line means the read or the JSON check failed; fix that before retrying. If `create` returns `AlreadyExists`, someone has already written rules from the console. Stop and compare the two copies before you replace anything; the 1Password app may still have the older version in the item's history.

4. Check that the backup runs again:

    ```bash
    kubectl -n rustpit get pushsecret rustpit-rules-backup
    ```

    Expected result: `Status` is `Synced`. A failed push only retries; it never deletes or blanks the 1Password item. `Forbidden` or `403` in `kubectl -n rustpit describe pushsecret rustpit-rules-backup` means the Connect token in the 1Password item `external-secrets` cannot write to `homelab-prod`. Issue a token with read and write access to that vault, then update the item.

To compare the two copies without printing either one:

```bash
set -o pipefail
a="$(kubectl -n rustpit get secret rustpit-rules -o jsonpath='{.data.rules\.json}' | base64 -d | shasum -a 256)" &&
  b="$(op read --no-newline "op://homelab-prod/rustpit-rules/rules_json" | shasum -a 256)" &&
  [ "$a" = "$b" ] && echo match || echo "mismatch or read failed"
```

Expected result: `match`, once the PushSecret has synced after the last rule edit.

## Prerequisites

1. Verify 1Password item `rustpit` in vault `homelab-prod` has both `hmac_key` (64 hex chars from `openssl rand -hex 32`) and `write_token` fields. `write_token` is the console password. rustpit accepts any value; use one that is hard to guess, because no limit applies to failed attempts.
2. Confirm both `rustpit` pods and the `redlib-sfw` pod are `Ready`:

```bash
kubectl get pods -n rustpit
kubectl get pods -n redlib -l app.kubernetes.io/name=redlib-sfw
```

Expected result: two `rustpit` pods `1/1 Running` and two `redlib-sfw` pods `1/1 Running`.

## Verify the Redlib route

Check that `redlib-route` reports `Accepted=True` and `ResolvedRefs=True` on the external gateway.
The `redlib` ReferenceGrant in `rustpit` permits only the gate Service as a backend.

### Check the data plane

Port-forward the rustpit data plane and verify `Host: redlib.vanillax.me` proxies to `redlib-sfw`:

```bash
kubectl -n rustpit port-forward svc/rustpit 18080:8080
```

In a second terminal:

```bash
curl -fsSI -H "Host: redlib.vanillax.me" http://127.0.0.1:18080/
```

Expected result: `HTTP/1.1 200 OK` from the `redlib-sfw` backend.

### Check the admin API

Verify the admin API and health probe on port `8081`:

```bash
kubectl -n rustpit port-forward svc/rustpit 18081:8081
```

In a second terminal:

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:18081/api/rules
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:18081/healthz
```

Expected result: `401` on `/api/rules` without a token and `200` on `/healthz`.

## Cutover and rollback

Before the cutover to the gate, both gate pods must be `Ready` and this check must pass:

```bash
kubectl -n rustpit port-forward svc/rustpit-gate 18082:8080
curl -fsSI -H "Host: redlib.vanillax.me" http://127.0.0.1:18082/
```

Expected result: `HTTP/1.1 200 OK`. The gate also answers `200` from `redlib-sfw` when it cannot reach `rustpit`, so confirm which path answered. Run `curl` about 10 times, wait 1 minute, then run the Prometheus query from [Public visitors get SFW](#public-visitors-get-sfw).

Expected result: `gate_pass` has a rate, and `gate_fail_safe` and `gate_error` have none. Do not merge the route change when `gate_fail_safe` has a rate.

To restore proof of work, revert the public route to `anubis:8923` in the Redlib namespace.
Keep the gate as the Anubis target. Never send public traffic to the unrestricted `redlib` Service.

## Source of truth

| Component | Path |
|---|---|
| rustpit deployment and RBAC | `my-apps/personal-projects/rustpit/` |
| Gate tier | `my-apps/personal-projects/rustpit/gate-deployment.yaml`, `gate-service.yaml`, `gate-pdb.yaml`, `gate-vpa.yaml` |
| `fail_safe` pit | `my-apps/personal-projects/rustpit/hosts.yaml` |
| Rules backup to 1Password | `my-apps/personal-projects/rustpit/pushsecret.yaml` |
| `redlib-sfw` pit backend | `my-apps/media/redlib/sfw/deployment.yaml` |
| Redlib public route | `my-apps/media/redlib/httproute.yaml` |
| Cluster-wide Cilium policy | `infrastructure/networking/cilium/policies/block-lan-access.yaml` |
| Hermes secret wiring | `my-apps/ai/hermes/externalsecret.yaml` |
