# Run Postgres in this cluster

Each database runs as a Postgres Deployment with a volume that kopiur backs up.
Use this guide to check the database or recover its files. Do not reinstall the retired CNPG operator.

![The latest successful backup contains the earlier writes. Later writes are absent after recovery.](../../assets/figures/timing.svg)
![After a successful restore, check the pod, then read familiar application data. A running container alone cannot confirm the contents.](../../assets/figures/verify.svg)

[Check database health](#check-that-a-database-is-healthy) · [Inspect a waiting PVC](#a-pending-pvc-is-usually-good-news) · [Create a database](#the-pattern)

## The short version

To create a database, follow [the pattern](#the-pattern) and run `/project:new-database <app>`.

!!! tip
    - A database here is an ordinary app. It is a Deployment that runs the
      official `postgres` image, a Service, a PVC (the request for a disk), and
      a small backup stub.
    - Git is the only place to make a change. Argo CD applies your commit to
      the cluster. Argo CD also reverts a `kubectl edit` within minutes.
    - kopiur makes a backup of the database volume once a day. Databases with
      data that cannot be re-created get a backup every 6 hours.
    - When a backup matches, kopiur restores the selected backup before the PVC binds.
      This is restore-before-bind. You lose changes made after that backup.
    - A `Pending` claim can mean a restore is running or the repository is unreachable.
      [Check the restore](#a-pending-pvc-is-usually-good-news) before you change anything.
    - A rollback discards writes after the selected backup. Review the stop conditions in
      [Level 2](#level-2-roll-the-database-back-to-the-last-snapshot).

## How it works

![After a wipe, Omni supplies machine settings, Git supplies manifests, 1Password supplies credentials and Kopia supplies the database backup.](../../assets/postgres-nuke-lifecycle.svg){ .recovery-map }

Keep the machine configuration outside the cluster too. You can recover writes only through the selected backup.
[Open the lifecycle diagram](../../assets/postgres-nuke-lifecycle.svg).

Three loops run all the time. They explain most of the behavior on this page.

| Loop | When it runs | What it does |
|---|---|---|
| 1. Argo CD | About every 3 minutes, and on each Git push | Compares the cluster with Git and makes the cluster match. It recreates objects you deleted and reverts objects you edited. |
| 2. kopiur backup | On a daily cron per database, or every 6 hours for data that cannot be re-created | Takes a CSI snapshot of the PVC and uploads it to the Kopia repository on RustFS. |
| 3. kopiur restore-before-bind | When a protected PVC is created | Checks the selected source. If a backup matches, the mover fills the volume before it binds. |

Postgres keeps running during a backup. Before the CSI snapshot, a kopiur hook
runs `CHECKPOINT` in the database. The CSI snapshot is crash-consistent, which
means it looks like the disk after a power cut. Postgres is built to recover
from that state. On start, it replays its write-ahead log (WAL), the journal of
recent changes.

Because of loops 1 and 3, you recover by deleting. You do not copy data back by
hand. You delete the broken object, Argo CD recreates it from Git, and loop 3
fills in the data. A full cluster rebuild works the same way.

Gitea is the reference database. Copy it.

| Piece | File (reference) | What it is |
|---|---|---|
| The database | `my-apps/development/gitea/postgres-19/deployment.yaml` | Plain `postgres:19.x` Deployment, `Recreate` strategy, runs as uid 999 |
| The address apps use | `my-apps/development/gitea/postgres-19/service.yaml` | `gitea-postgres-19.gitea.svc.cluster.local:5432` |
| The disk | `my-apps/development/gitea/postgres-19/pvc.yaml` | Longhorn PVC whose `dataSourceRef` points at the kopiur `Restore` |
| The backup stub | `my-apps/development/gitea/kopiur/gitea-postgres-19-data.yaml` | `SnapshotPolicy` (daily) + `SnapshotSchedule` + `Restore` |
| The password | 1Password, through an ExternalSecret, into `gitea-db-secret` | Never in Git. See [the password rule](#gotcha-4-the-password-lives-in-two-places) |

This pattern restores a whole volume from the selected backup. It has no
point-in-time recovery (PITR), no replicas, and no automatic failover. If you
need one of those, start a separate design review first.

```mermaid
flowchart TB
  accTitle: PostgreSQL snapshot recovery and its limits
  accDescr: The deployed database pattern is plain PostgreSQL with PGDATA and WAL on one PVC, restored through Kopiur. Point-in-time recovery and database failover would require a separate design review; CNPG is retired.

  NEED{"`Need PITR, replicas,
  automated failover,
  or near-zero RPO?`"}

  REVIEW["`Separate design review
  Not supplied by the current pattern
  CNPG is retired`"]

    DEPLOY["`DEPLOYED: Plain PostgreSQL
    Recreate Deployment`"]
    PVC["`One PVC
    PGDATA and WAL`"]
    KOPIUR["`Kopiur
    restore-before-bind`"]
    DEPLOY plain1@--> PVC
    PVC plain2@--> KOPIUR

  NEED yes@-- "YES" --> REVIEW
  NEED no@-- "NO" --> DEPLOY

  classDef decision fill:#9aa8b366,stroke:#9aa8b3,stroke-width:2px
  classDef external fill:#d8ad5533,stroke:#d8ad55
  classDef desired fill:#7bc39733,stroke:#7bc397
  classDef controller fill:#70bcc433,stroke:#70bcc4
  class NEED decision
  class REVIEW external
  class DEPLOY,PVC,KOPIUR desired

  yes@{ animation: fast }
  no@{ animation: fast }
  plain1@{ animation: slow }
  plain2@{ animation: slow }
```

### The pattern

The example paths below start in `my-apps/development/gitea/`. A database is four
pieces in the directory of the app that owns it. Use `/project:new-database <app>`
to create them. Do not write the four files from memory.

| Piece | Key points |
|---|---|
| `postgres-19/deployment.yaml` | `postgres:<MAJOR.MINOR>` pinned; `Recreate`; uid/gid/fsGroup **999**; volume mounted at `/var/lib/postgresql`; `POSTGRES_DB`/`POSTGRES_USER`/`POSTGRES_PASSWORD` env declare the database on first (empty-volume) boot, with no admin tool; `--data-checksums`; `pg_isready` startup/readiness/liveness probes; 60s termination grace |
| `postgres-19/service.yaml` | named port `postgres`/5432 |
| `postgres-19/pvc.yaml` | `longhorn`, a `dataSourceRef` pointing at the kopiur `Restore`, and the two masking annotations |
| `kopiur/gitea-postgres-19-data.yaml` | stub with mover `999:999`, **daily** retention tier (`keepDaily: 7, keepWeekly: 8`), distinct cron minute |

The pattern has three limits:

- You can recover only to a backup. Check which backup the `Restore` selected.
  The daily tier schedules one backup a day. Data that cannot be re-created gets one every 6 hours.
- There are no replicas and no failover. One pod runs, with the `Recreate` strategy.
- A Postgres major upgrade is a manual dump and restore. Renovate automates
  minor and patch versions only.

The CSI snapshot that kopiur reads is crash-consistent. Postgres recovers from
it by WAL replay on start. `--data-checksums` lets Postgres detect a page that
was only half written. The startup probe allows about five minutes before the
liveness probe can restart the container. For a large database, set that time
from the recovery time you measure.

## Check that a database is healthy

All of these commands only read. Run them before you decide that something is
broken. The examples use gitea. Replace the namespace and the app name.

```bash
# 1. Pod running and ready?
kubectl -n gitea get pod -l app=gitea-postgres-19
# EXPECT: 2/2 Running (postgres + metrics exporter), restarts not climbing

# 2. Is the claim bound?
kubectl -n gitea get pvc gitea-postgres-19-data
# Expect Bound. Check free space separately inside the mounted volume.

# 3. Backups actually happening? (THE most important check)
kubectl -n gitea get snapshot
# EXPECT: newest Snapshot no older than its schedule (1 day, or 6h on the
# 6-hourly tier), phase Succeeded, non-zero files. If the newest Snapshot is
# older than that, fix the backup first. See the kopiur architecture doc.

# 4. Talk to the database directly (troubleshooting only, changes nothing):
kubectl -n gitea exec -it deploy/gitea-postgres-19 -c postgres -- \
  psql -U gitea -d gitea -c 'select version();'
```

For trends, use Grafana. The postgres exporter sidecar publishes connection
counts, database size, and long-running-query gauges for each database that
carries it. See [Metrics](#metrics-seeing-inside-the-database).

## Five rules for database changes { #the-gitops-gotchas-why-your-instinct-is-wrong-here }

These five rules surprise people who are used to `kubectl` changes or managed
databases. Each rule has a reason.

### Gotcha 1: `kubectl edit` doesn't stick

Applications under `my-apps` run with self-heal on. Argo CD reverts every live
edit, including `kubectl scale --replicas=0`, usually within a few minutes. This
is intended. It guarantees that Git alone can rebuild the cluster.

Change the YAML in Git, push, and let Argo CD sync. If the database must go
down now, use [the restore ladder](#the-restore-ladder-start-at-level-0-escalate-only-if-needed).
Its steps work with self-heal.

### Gotcha 2: every database change causes a short outage (on purpose)

The Deployment uses `strategy: Recreate`. The old pod stops completely before
the new pod starts. A `ReadWriteOnce` disk requires this, because it attaches to
one node at a time.

Do not switch to `RollingUpdate` to remove the downtime. `RollingUpdate` tries
to attach one disk to two pods. The new pod then stays in `ContainerCreating`
with a `Multi-Attach error`, and it never recovers.

Expect about 30 to 60 seconds without the database on each image or
configuration change. The apps reconnect without help.

### Gotcha 3. Plan for a restart or a major upgrade { #gotcha-3-version-bumps-minors-are-free-majors-are-a-project }

Renovate updates minor versions automatically, for example
`postgres:18.3 → 18.4`. A minor update is safe because the data format does not
change.

A major update, for example `18 → 19`, is different. A Postgres data directory
works with one major version only. If you merge a major update, the pod
crash-loops on its old data directory. Renovate therefore holds major updates
until you approve them by hand.

To do a major update on purpose, run the new version next to the old one:

1. Stage a second Deployment, Service, PVC and kopiur stub for the new major. No app connects to it.
2. Rehearse: from the new pod, pipe `pg_dump` of the old server into `pg_restore --single-transaction --exit-on-error` on a scratch database. Compare row counts.
3. Stop writes on the old server, then run the same copy into the empty target database.
4. Compare row counts, sequence values and index counts again.
5. Switch the app's database host, or the Service selector, in a second PR.
6. Remove the old Deployment and PVC in a third PR.

Three rules for step 3 and step 4:

- Do not scale the app down. Argo CD self-heal reverts it. Run
  `ALTER DATABASE <db> SET default_transaction_read_only = on` on the old server and end its sessions.
- Some clients ignore that setting. Temporal opens every transaction as `READ WRITE`. For such a
  client, end the sessions and rename the old database; rename it back to roll back.
- A dump does not carry database-level settings. Read `pg_db_role_setting` on the old server and
  run the same `ALTER DATABASE ... SET` on the new one.

### Gotcha 4: the password lives in two places

The 1Password item fills the Kubernetes Secret. Postgres also stores the
password inside its own data, and the copy in the data is the one Postgres
checks. The environment variables matter only on the first start of an empty
volume. Two rules follow.

A change in 1Password alone does not change the database password. The app then
sends a password that Postgres rejects. Rotate in this order:

1. Run `ALTER ROLE ... WITH PASSWORD` in psql. Authenticate with the current password.
2. Update 1Password.
3. Restart the consumers.
4. Verify the consumers before you discard the old credential.

Keep the password and the SQL out of Git and out of your shell history.

After a restore, the database has the password from the time of the backup. If
someone rotated the password after that backup, the app gets authentication
errors. Run the `ALTER ROLE` again with the current 1Password value.

### Gotcha 5: the PVC's odd annotations matter

The database PVC carries the annotations `argocd.argoproj.io/compare-options`
and `argocd.argoproj.io/sync-options`, and a `dataSourceRef`. Kubernetes does
not allow a change to `dataSourceRef` after the PVC is created. The annotations
stop Argo CD from trying to change that field again and again.

Do not remove the annotations. Without them, the PVC shows a permanent
`ComparisonError` or stays OutOfSync. A PVC that looks OutOfSync but is `Bound`
and works is fine.

## Why is the claim still pending? { #a-pending-pvc-is-usually-good-news }

The PVC stays `Pending` during the backup lookup and the copy. Check the `Restore` status and events to distinguish progress from a failed lookup.

![A matching backup restores the volume. No match can allow an empty volume. An outage blocks the claim.](../../assets/postgres-restore-decision.svg){ .recovery-map }

A reachable repository can return no match if the database is new or the backup identity changed.
Recreating only the PVC can reuse the backup that the existing `Restore` selected.
[Confirm the selected backup](../storage/kopiur-backup-architecture.md#4-restore-before-bind-flow-the-dr-magic).
[Compare the three outcomes](../../assets/postgres-restore-decision.svg).

| State when the PVC is created | Result |
|---|---|
| A backup matches | The mover copies the selected backup before the PVC binds. Postgres can then start and replay its WAL. |
| No backup matches the configured identity | `Continue` allows an empty volume. Stop if the database should contain data. |
| The Kopia repository is unreachable (NAS down, S3 credentials broken) | The PVC stays `Pending` and kopiur retries. The outage cannot trigger an empty volume. Check repository access. |

Watch the restore:

```bash
# Watch the hydration:
kubectl -n <ns> get restore <pvc-name>-restore
kubectl -n <ns> get events --sort-by=.lastTimestamp | tail -20
```

After the PVC binds, the startup probe gives Postgres about 5 minutes to replay
its WAL. Do not delete a pod because it starts slowly.

## Choose the smallest recovery that fits the failure { #the-restore-ladder-start-at-level-0-escalate-only-if-needed }

### Level 0: pod crashed, node rebooted, OOM-kill

Do nothing. Kubernetes restarts the pod, and Postgres replays its WAL as it does
after a power cut. No data is lost. If it happens again, run
`kubectl -n <ns> get events`.

### Level 1: database is up but the app can't reach it

This is a connection problem, not a data problem. Do not restore anything.
Check these in order:

1. The Secret is in sync: `kubectl -n <ns> get externalsecret`.
2. The app points at the correct Service name.
3. Nobody rotated the password without the `ALTER ROLE` step (gotcha 4).

### Level 2: roll the database back to the latest matching backup { #level-2-roll-the-database-back-to-the-last-snapshot }

Use this procedure only if the latest matching backup predates the damage.
It cannot recover an arbitrary point in time. A missed backup can make the loss window longer than the schedule.

1. Identify the namespace, database claim, `Restore` and Postgres pod from the app manifests.
2. Check the target and its backups. Replace all placeholders before running commands.

```bash
kubectl -n <ns> get pvc,restore,pod
kubectl -n <ns> get snapshot --sort-by=.metadata.creationTimestamp
kubectl -n <ns> describe snapshot <snapshot>
```

!!! danger "Deleting the claim can delete the database"
    Confirm that the selected backup belongs to this database and reached `Succeeded`.
    Record its ID, time and file count. Verify that Argo CD manages the claim and `Restore` with self-heal enabled.
    Get approval for the outage and lost writes.
    Stop if the backup is missing, too old or already contains the damage.

Pause all writers before deleting anything. For a simple app, set the app Deployment's replicas to zero in a maintenance PR.
Keep Postgres running. A live scale command alone fails because Argo CD restores the count from Git.
After sync, confirm that the app pods have stopped. Check for jobs, autoscalers and other clients.
Stop here if any writer can still connect. Preserve a separate copy of the current data before proceeding.

A `Restore` remembers its first selection. Recreate it so kopiur can select a fresh backup.
Check that each deletion succeeds before continuing. The claim can wait for the pod to release it.

```bash
kubectl -n <ns> delete restore <restore>
kubectl -n <ns> delete pvc <pvc> --wait=false
kubectl -n <ns> delete pod <postgres-pod>
```

Argo CD recreates the missing objects. Check the [selected backup ID](../../disaster-recovery.md#post-restore-acceptance).
Expect a `Completed` restore with the intended ID, a `Bound` claim and a ready database.

If the ID differs or the database fails to start, keep writers stopped.
Inspect the [restore conditions](../../disaster-recovery.md#signs-of-a-real-problem) before another attempt.
Reverting Git cannot recover lost writes.

[Check database health](#check-that-a-database-is-healthy). Query a known record from before the backup.
After it matches, revert the maintenance change through a PR. Wait for Argo CD to restart the app pods.
Confirm that the app reconnects and can save and read a new record.

### Level 3. Several components failed { #level-3-the-whole-namespace-is-wrecked }

List the claims and backups for the namespace. Identify data that Git and kopiur cannot recreate.
Recover affected volumes individually. Deleting a namespace also removes unrelated claims and can destroy unprotected data.

### Level 4. The cluster is gone { #level-4-the-whole-cluster-is-gone }

Follow the [disaster recovery runbook](../../disaster-recovery.md). Verify each database after the cluster returns.

## Metrics: seeing inside the database

A plain Postgres Deployment can carry a small `postgres-exporter` sidecar. It
publishes database internals to Prometheus and Grafana. The reference is
`my-apps/development/gitea/postgres-19/`. Copy three pieces for another database:
the sidecar in the Deployment, the `metrics` port on the Service, and
`servicemonitor.yaml`.

| Metric | Question it answers |
|---|---|
| `pg_stat_activity_count` vs `pg_settings_max_connections` | Are the connections running out? Above 80% for a long time means an app leaks connections. |
| `pg_database_size_bytes` | Will the PVC fill up? Watch the trend and resize the PVC in Git before it is urgent. |
| `pg_stat_activity_max_tx_duration` | Is something stuck? A transaction that stays open for minutes usually means a hung migration or a lock queue. |
| `pg_up` | Can the exporter reach Postgres? If it is 0, the database or its password is the problem, not the metrics. |

## The never-do list

- Never use `RollingUpdate` on the database Deployment (gotcha 2).
- Never merge a Postgres major version update without the dump and restore (gotcha 3).
- Never rotate the password with a 1Password edit alone (gotcha 4).
- Never remove the PVC's compare and sync annotations or its `dataSourceRef`
  (gotcha 5).
- Never create or edit kopiur `SnapshotPolicy`, `SnapshotSchedule`, or `Restore`
  objects by hand. They come from Git. The level 2 delete is the only allowed
  live action on them.
- Never remove the `dataSourceRef` from a `Pending` PVC to make it bind empty.
  That turns a delayed restore into permanent data loss.

## Related

- [How kopiur backup and restore work](../storage/kopiur-backup-architecture.md): loops 2 and 3 in detail
- [Why the kopiur mover runs as the data owner](../storage/kopiur-mover-permissions.md): the uid:gid to set when you add a backup
- [Disaster recovery runbook](../../disaster-recovery.md): levels 3 and 4 in full, and the restore canary
