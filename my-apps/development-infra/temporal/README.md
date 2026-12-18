# temporal: server (cluster side)

Self-hosted Temporal server for the cluster. This directory deploys the
**server**. Application workers (e.g. `news-reader-temporal-worker`,
`radar-ng`'s temporal worker) live in their own sibling dirs and connect
through `Connection` CRs from the
[Temporal Worker Controller](../../../infrastructure/platform/temporal-worker-controller/).

Read this together with `news-reader/temporal/README.md` (in the news-reader
repo). Between them they cover the server side and the app side of the same system.

---

The [safe deployment runbook](../../../docs/domains/temporal/safe-deployments.md) covers worker release gates, retained configuration and pinned-run recovery.

## What this dir deploys

```mermaid
flowchart LR
    subgraph chart[Helm chart go.temporal.io/helm-charts@1.7.0]
        FE[frontend<br/>:7233 gRPC]
        HIST[history]
        MATCH[matching]
        IWK[server-worker<br/>internal]
        WEB[temporal-web<br/>UI]
        ADM[admintools]
        JOB[schema-job<br/>argo sync-wave -1]
    end

    PG[(Plain PostgreSQL<br/>Longhorn RWO + kopiur<br/>temporal + temporal_visibility)]
    SECRET[externalsecret<br/>temporal-db-secret]
    HR[HTTPRoute<br/>temporal.vanillax.me]

    JOB -- "manageSchema migrations" --> PG
    FE -- writes --> HIST
    FE -- enqueues --> MATCH
    HIST <-- reads/writes --> PG
    MATCH <-- reads --> PG
    SECRET --> FE
    SECRET --> HIST
    SECRET --> MATCH
    SECRET --> IWK
    SECRET --> JOB
    WEB -- gRPC --> FE
    HR --> WEB
```

| Component   | Role |
|-------------|------|
| `frontend`  | gRPC API the SDKs and `temporal` CLI talk to (port 7233). |
| `history`   | Owns workflow history. Replays and persists events to PG. |
| `matching`  | Owns task queues; long-poll endpoint workers connect to. |
| `worker`    | **Internal** server worker. Runs Temporal's own background workflows (archival, retention, schedule trigger). Distinct from *your* application workers. |
| `web`       | UI at `temporal.vanillax.me`. |
| `admintools`| Side-pod with `tctl` / `temporal` CLI shells out to. Use it through `kubectl exec`. |
| schema Job  | Runs `temporal-sql-tool` migrations against PG before pods boot. |

---

## Files

```
kustomization.yaml      # Helm chart inflation + JSON patches for ArgoCD sync waves
values.yaml             # Helm values: image pin, persistence (PG), resources
namespace.yaml          # `temporal` namespace
namespace-init-job.yaml # Post-install Job — creates the `default` Temporal namespace
externalsecret.yaml     # Pulls Postgres creds from 1Password into `temporal-db-secret`
httproute.yaml          # Gateway API route: temporal.vanillax.me → temporal-web
prometheusrule.yaml     # Timer DLQ and missing-visibility alerts
postgres/               # Plain Postgres, Longhorn RWO PVC, exporter, ServiceMonitor
kopiur/                  # Postgres backup and restore policy
scripts/
  seed-namespaces.sh    # Mounted by namespace-init-job; idempotent `tctl namespace register`
```

---

## How the bring-up sequence works

ArgoCD applies this app in sync-wave order. SQL schema
migrations **must run before any temporal server Pod boots**. Otherwise
`history` panics with "schema mismatch."

```mermaid
sequenceDiagram
    autonumber
    participant Argo as ArgoCD
    participant PG as Plain PostgreSQL
    participant Job as schema-job<br/>(sync-wave -1)
    participant Server as temporal-{frontend,history,matching,worker}
    participant Seed as namespace-init-job<br/>(PostSync)
    participant CLI as tctl seed-namespaces.sh

    Argo->>PG: Postgres Deployment starts in sync wave -2
    Argo->>Job: Sync wave -1 — apply schema-job
    Job->>PG: temporal-sql-tool setup-schema + update-schema
    PG-->>Job: done
    Argo->>Server: Sync wave 0 — apply Deployments
    Server->>PG: gRPC startup → schema check passes
    Argo->>Seed: PostSync — namespace-init-job
    Seed->>CLI: seed-namespaces.sh
    CLI->>Server: `temporal operator namespace create default`
```

The JSON patch in `kustomization.yaml` enforces this order:

```yaml
patches:
  - target: {kind: Job, labelSelector: helm.sh/chart}  # only the chart's Jobs
    patch: |
      - op: add
        path: /metadata/annotations/argocd.argoproj.io~1sync-wave
        value: "-1"
      - op: remove
        path: /spec/ttlSecondsAfterFinished
```

The selector is intentional. Without it, the patch would also hit our
own `temporal-namespace-seed` Job (the `PostSync` namespace creator).

The schema Job is a **plain resource, not an Argo hook**, unlike most Jobs in
this repo. Argo CD skips every hook in a partial (self-heal) sync, and a
known bug ([argo-cd#27875](https://github.com/argoproj/argo-cd/issues/27875))
can turn a real upgrade into a self-heal sync. That happened on the 1.33.0
bump: the servers rolled and the migration never ran. A plain resource is
part of every sync that sees it missing.

Why this is safe for an immutable Job:

- The chart names it `temporal-schema-<chart version>-1`, and its image is the
  chart's default `admin-tools` tag. A chart bump makes a new Job; the old one
  is pruned. A server image bump alone does not touch the Job.
- No `ttlSecondsAfterFinished`: the finished Job stays, so Argo sees it as
  Synced and does not rerun it.
- `activeDeadlineSeconds: 1800`: a stuck migration ends as a failed Job instead
  of running forever. A multi-wave sync then fails; a sync where the Job is the
  last task may already have reported success, so check the Job itself.

Changing anything in the Job's rendered pod spec without a chart bump makes
the sync fail with "field is immutable". That covers the DB host, database
names, user and secret, the `admin-tools` image and scheduling, and the schema
resources. Delete the old Job, then start a full sync.

If the Job fails:

1. Read its logs and fix the cause.
2. Delete the Job.
3. Start a full sync. Argo does not auto-retry a failed sync of the same commit.
4. Check the Job reached `Complete` before you trust the sync status.

---

## Persistence: plain PostgreSQL on Longhorn

The chart does not own a bundled database. This Application runs one plain
PostgreSQL Deployment backed by a Longhorn RWO volume and kopiur backups:

```yaml
# excerpt from values.yaml
server:
  config:
    persistence:
      defaultStore: default
      visibilityStore: visibility
      datastores:
        default:    {sql: {databaseName: temporal,            connectAddr: temporal-postgres-19.temporal.svc.cluster.local:5432, ...}}
        visibility: {sql: {databaseName: temporal_visibility, connectAddr: temporal-postgres-19.temporal.svc.cluster.local:5432, ...}}
```

`postgres/deployment.yaml` serves two databases: workflow history and
searchable visibility. Its RWO Deployment uses `Recreate`, and
`kopiur/temporal-postgres-data.yaml` provides restore-before-bind backups.
The PVC is on `longhorn-wired-ha`: two synchronous replicas on distinct
wired-storage nodes, and the pod is pinned to wired nodes as well. This is one
database instance, not database HA. Longhorn survives one node or disk loss
with a full copy intact; kopiur is the independent restore path. Changing the
StorageClass again is a restore-before-bind recreation, see
[pvc-storageclass-migration.md](../../../docs/domains/storage/pvc-storageclass-migration.md).

> **`numHistoryShards: 1`** is set in our values.yaml. This is
> **permanent for this Temporal database**. Changing it requires a new
> control plane and data migration. The shared cluster stays at one shard;
> the dedicated Radar control plane is planned with 32 from its first boot.

---

## Versions and upgrades

```yaml
# kustomization.yaml (excerpt)
helmCharts:
  - name: temporal
    repo: https://go.temporal.io/helm-charts
    version: 1.7.0          # chart version — renovate auto-bumps via .github/renovate.json5
    valuesFile: values.yaml

# values.yaml (excerpt)
server:
  image:
    repository: temporalio/server
    tag: 1.31.2             # server version override — chart's default lags real releases
```

The chart and the server image version independently. The chart
controls Helm templates (Deployments, Services, etc.). The image tag
controls the actual `temporalio/server` binary. The chart's bundled
default often lags Temporal's releases, so we pin the image
explicitly.

When bumping the server image:
1. Read [Temporal server release notes](https://github.com/temporalio/temporal/releases).
2. If the bump crosses a schema migration boundary, the schema Job
   runs automatically (sync-wave -1). Watch its logs the first time.
3. The schema Job uses the chart's `admin-tools` image, so a server minor
   bump (new schema) needs the matching chart bump. A server-only patch bump
   is fine.

---

## Web UI

```
https://temporal.vanillax.me   (Cloudflare tunnel → Cilium gateway-external)
```

The HTTPRoute in `httproute.yaml` routes to the UI. The UI is
unauthenticated today. If you expose it externally to multiple
people, gate it with Cloudflare Access on the tunnel.

For local access only:
```bash
kubectl -n temporal port-forward svc/temporal-web 8080:8080
# open http://localhost:8080
```

---

## Server vs Worker Controller: two operator-style pieces

This distinction confuses everyone the first time:

| Thing | Where | What it manages |
|---|---|---|
| **Temporal server** | `my-apps/development-infra/temporal/` (this dir) | The server itself: frontend, history, matching, web, server-worker. Deployed with the official Helm chart. |
| **Temporal Worker Controller** | `infrastructure/platform/temporal-worker-controller/` | A *Kubernetes controller* (CRD-based). Watches your `WorkerDeployment` CRs and turns each into a versioned `apps/v1 Deployment`. Handles Worker Versioning rollouts. |

You can run the server without the worker controller. Workers would
be plain Deployments and you'd lose progressive rollouts. We use
both because we want Worker Versioning.

---

## Per-application workers in this cluster

| App | Path |
|---|---|
| `news-reader-temporal-worker` (news-digest task queue) | `my-apps/personal-projects/news-reader/temporal-workers/` |
| `radar-ng` workers | `my-apps/personal-projects/radar-ng/temporal-workers/worker-pools.yaml` |
| `deal-scout` worker | `my-apps/personal-projects/deal-scout/temporal-workers/temporal-worker-deployment.yaml` |

Each ships its own `Connection` CR pointing at
`temporal-frontend.temporal.svc.cluster.local:7233` and its own
`WorkerDeployment` CR. They are independent Apps in ArgoCD.

---

## Operations cheatsheet

```bash
# Check server is healthy
kubectl -n temporal get pods
kubectl -n temporal logs deploy/temporal-frontend --tail=50

# Open a tctl shell inside the cluster (admintools sidecar)
kubectl -n temporal exec -it deploy/temporal-admintools -- bash
# now you can run `temporal workflow list ...`, etc.

# Force the Temporal server/schema ArgoCD app to resync after editing values.
# PostgreSQL is part of this same Application.
argocd app sync my-apps-temporal

# Check schema migration logs
kubectl -n temporal logs job/temporal-schema-1.x.y

# Watch the namespace-init job (first install only)
kubectl -n temporal logs job/temporal-namespace-seed
```

### Timer DLQ alert runbook

A non-zero timer DLQ is a control-plane incident. A Schedule can still look
`RUNNING` while its durable `TimerFired` task is stranded. Application-level
manual triggers can produce fresh runs, but they do not repair that timer.

Inventory first:

```bash
kubectl -n temporal exec deploy/temporal-admintools -- \
  tdbg dlq list --print-json

kubectl -n temporal exec deploy/temporal-admintools -- \
  tdbg dlq read --dlq-type 2 --cluster active --target-cluster active \
  --last-message-id <last-id> --max-message-count 100
```

For every message, identify the namespace, workflow ID, run ID, task type,
and current workflow state. Coordinate with every affected application owner.
DLQ merge uses prefix semantics, so you cannot skip a message in the middle.

Only after the exact prefix is approved, re-enqueue it and watch the job:

```bash
kubectl -n temporal exec deploy/temporal-admintools -- \
  tdbg dlq merge --dlq-type 2 --cluster active --target-cluster active \
  --last-message-id <approved-prefix-last-id>

kubectl -n temporal exec deploy/temporal-admintools -- \
  tdbg dlq job describe --job-token '<token>'
```

Then list the DLQ again and verify affected schedules fire naturally for at
least two cadences. Manual triggers prove nothing. Never purge a DLQ,
and do not delete or recreate schedules as an automatic recovery action.

---

## Further reading

- [Tips for running Temporal on Kubernetes](https://temporal.io/blog/tips-for-running-temporal-on-kubernetes): the article this setup follows
- [Temporal Helm chart](https://github.com/temporalio/helm-charts)
- [Temporal Worker Controller](https://github.com/temporalio/temporal-worker-controller)
- [news-reader temporal worker README](https://gitea.vanillax.me/vanillax/news-reader/src/branch/main/temporal/README.md): application side of the same system, full worker-versioning walkthrough
