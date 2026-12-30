# ARTEX

[ARTEX](https://github.com/BaaRai/ARTEX), a security testing agent platform, at `https://artex.vanillax.me` on the internal gateway only.
It runs the official image `ghcr.io/baarai/artex` (tag and digest in `deployment.yaml`) and uses the local model via Bifrost (`muse-glimmer-1.5-30b-uncensored`). No cloud model or key is configured.

```mermaid
flowchart LR
  LAN[LAN client] -->|https, technitium DNS| GW[gateway-internal-technitium]
  GW -->|reserved:ingress, 8787| A[artex]
  A -->|5432| PG[artex-postgres-16]
  A -->|8080, via bifrost| V[Bifrost -> muse-glimmer-1.5-30b-uncensored]
  M[kopiur movers] -->|30292| S3[RustFS 192.168.10.133]
  M -->|6443| API[kube-apiserver]
```

## Before merge

1. **Network baseline live.** The `artex-namespace-baseline` change is merged and synced:
   `kubectl get ccnp artex-namespace-baseline` exists and
   `kubectl get ccnp default-deny-lan-egress -o jsonpath='{.spec.endpointSelector}'` shows the `NotIn [artex]` expression.
   Both must hold before any artex pod exists: an artex pod with the exclusion but no baseline has no policy and allows all traffic.
2. **Database password.** The `artex_db_password` field exists in the 1Password item `postgres-secrets`. Use letters and digits; the DSN template URL-escapes it anyway.

Merging deploys the app: the `my-apps` ApplicationSet picks up `my-apps/development/artex` as `my-apps-artex` in namespace `artex`.

## After the first sync

- Read the setup token from the log: `kubectl -n artex logs deploy/artex | grep -i 'setup token'`. Claim the admin account at `/setup` straight away: until then, anyone who can read pod logs (including the log pipeline) holds the token.
- Check the LLM line: `[engine] LLM configured from env: ollama / muse-glimmer-1.5-30b-uncensored`.
- Check the sandbox banner: `SANDBOX IS OFF (ARTEX_SANDBOX=off)`. That is expected here (see Security).
- Check the first snapshot of each PVC: `kubectl -n artex get snapshot` shows `Succeeded`.
- Check the network with Hubble: only cluster.local DNS, 5432, Bifrost 8080 and the gateway are forwarded; anything else from `artex` is dropped.
- Check the route: `curl --resolve artex.vanillax.me:443:192.168.10.52` answers, `curl --resolve artex.vanillax.me:443:192.168.10.49` does not.

## Configuration

| Setting | Where | Notes |
| --- | --- | --- |
| Non-secret env | `artex.env` (ConfigMap `artex-config`) | Key directory, LLM, noise profile, update check, sandbox, DNS enrichment. |
| `ARTEX_PG_DSN`, Postgres password | ExternalSecret `artex-db` | One 1Password field feeds both. |
| LLM profile | Postgres, after a save in the UI | A saved profile wins over env. After the first save, `ARTEX_LLM_*` changes here do nothing. |
| `ARTEX_TRUSTED_PROXIES` | Unset | Unset, every user behind the gateway shares one login rate-limit budget (10 a minute). Setting it to the envoy addresses would make ARTEX trust `X-Forwarded-For`; not needed for one user. |

`ARTEX_LLM_PROVIDER=ollama` is ARTEX's keyless OpenAI Chat Completions mode; it talks to Bifrost and needs no Ollama.
`ARTEX_LLM_PRIVATE_ENDPOINTS` lets the UI model list reach that one private `host:port` and nothing else private.

## Security

- **Sandbox off.** v0.7.1 defaults to `ARTEX_SANDBOX=required`, which runs each task in a Docker container through `artex-runner` and needs the Docker socket. Talos has none, so `artex.env` sets `ARTEX_SANDBOX=off`: agent commands run inside the ARTEX pod as uid 10001. The Cilium policies are then the only network boundary for those commands. ARTEX logs a `SANDBOX IS OFF` banner on every start.
- **Server.** Root with only `CHOWN DAC_OVERRIDE FOWNER FSETID KILL SETGID SETUID`, no privilege escalation, RuntimeDefault seccomp, no service account token.
- **Agent commands.** These are Bash, shell, custom tools and MCP. They drop to uid 10001. `-exec-uid 10001 -exec-gid 10001` makes a failed drop stop the server.
- **Recording proxy.** It listens on `127.0.0.1:8788` and has no Service port.
- **Network.** DNS answers only `cluster.local` names. There is no egress to scan targets, the internet or the LAN. Add targets one at a time, each with separate approval, as an extra CiliumNetworkPolicy.
- **Database credential.** An agent command shares the pod's network identity, so it can reach Postgres on 5432. It has no credential: ARTEX removes `ARTEX_PG_DSN` from its environment after startup.

## Storage and backup

| PVC | Size | Holds | Mover |
| --- | --- | --- | --- |
| `artex-data` | 10Gi | Tasks, transcripts, traffic, executor home | uid 0 with `privilegedMode` (mixed owners, 0700 dirs) |
| `artex-keys` | 1Gi | `jwt.key`, `secret.key` (encrypts secrets stored in Postgres) | uid 0 |
| `artex-postgres-16-data` | 5Gi | Postgres 16 | 999, `CHECKPOINT` hook |

All three PVCs restore before bind from kopiur. A first install binds empty.
Keep the keys and the database restored as a pair: an old `secret.key` cannot read secrets stored after it.

## Known limits

- Postgres 16, not the repo's usual 19: it is the only major ARTEX v0.7.1 tests on. Renovate is held below 17.
- Renovate never automerges an ARTEX image bump: check each release's sandbox and env defaults first.
- Both Deployments use `Recreate`, the root `CLAUDE.md` rule for RWO PVCs, so every rollout has a short outage.
- Untested in the cluster: the capability set, the isolation self-test, the `ingress`-entity-only allow and the mover egress. Check them with the pod log and Hubble after the first sync.
