# Disaster recovery runbook

Use this runbook for a planned rebuild or a total cluster loss.
A rebuild deletes all Kubernetes objects and Longhorn volumes.
The Git repo, Kopia repository, 1Password vault and Omni machine configuration remain outside the cluster.

!!! danger
    The destructive steps need a clear decision from the operator. Do not run
    them as routine maintenance.

![A full rebuild destroys Kubernetes objects and Longhorn volumes. Redis and scratch data have no backup.](assets/figures/lost.svg)
![The Git repo supplies app definitions. The vault supplies credentials. The off-cluster Kopia repository holds protected data.](assets/figures/survivors.svg)

[Check the backups](#pre-nuke-checklist) before you start. Keep the Omni and Talos machine configuration outside the cluster.

Plain Postgres uses the same recovery path as other protected volumes. [Verify the database in the app](#post-restore-acceptance).

[Storage layout](storage-architecture.md) · [Restore behavior](domains/storage/kopiur-backup-architecture.md) · [Mover permissions](domains/storage/kopiur-mover-permissions.md)

<details markdown="1">
<summary>Trace all recovery stages</summary>

```mermaid
flowchart TB
  accTitle: Full-cluster disaster recovery sequence
  accDescr: Git, Omni configuration, 1Password, and Kopia survive outside the cluster. Talos is rebuilt, Argo bootstraps, application data restores, and health checks prove recovery.

  SURVIVE["`SURVIVES OUTSIDE THE CLUSTER
  Git desired state | Omni and Talos identity
  1Password credentials | Kopia snapshots
  protected application and Postgres volumes`"]

  subgraph RECOVERY["RECOVERY STAGES"]
    direction LR
    FAIL["`STEP 0 - Failure event
    Talos VMs, API
    and volumes gone
    Stop: prove backups first`"]
    TALOS["`STEP 1 - Rebuild Talos
    Omni provisions machines
    API and Cilium ready`"]
    ARGO["`STEP 2 - Bootstrap Argo
    root Application lands
    core dependencies reconcile`"]
    DATA["`STEP 3 - Restore data
    PVCs remain Pending
    Kopiur hydrates
    protected PVCs`"]
    PROVE["`STEP 4 - Prove recovery
    PVCs Bound
    app reads and writes pass
    backups resume`"]
    FAIL fail@--> TALOS
    TALOS talos@--> ARGO
    ARGO argo@--> DATA
    DATA data@--> PROVE
  end

  SURVIVE context@-.-> RECOVERY

  classDef survivor fill:#9aa8b333,stroke:#9aa8b3
  classDef failure fill:#dc8c8c33,stroke:#dc8c8c
  classDef controller fill:#70bcc433,stroke:#70bcc4
  classDef desired fill:#7bc39733,stroke:#7bc397
  classDef external fill:#d8ad5533,stroke:#d8ad55
  class SURVIVE survivor
  class FAIL failure
  class TALOS controller
  class ARGO,PROVE desired
  class DATA external

  fail@{ animation: fast }
  talos@{ animation: fast }
  argo@{ animation: fast }
  data@{ animation: fast }
```

</details>

The recovery is complete only when the objects, the credentials, and the data
are all back, and you have checked them.

[Preflight](#pre-nuke-checklist) · [Rebuild](#rebuild-sequence) · [Watch the restore](#what-to-expect-while-the-data-restores) · [Restore the registry](#in-cluster-registry-and-gitea-actions) · [Verify the result](#post-restore-acceptance)

---

## What dies and what survives

The Git repo holds the desired state. The 1Password vault holds credentials.
The Kopia repository holds backups. Keep each one available throughout the rebuild.

**Stop if you expect data and cannot find a matching backup.** A reachable repository can return no match.
In that case, `onMissingSnapshot: Continue` lets the volume bind empty.

!!! warning "Longhorn runs the V1 engine. Do not switch to V2"
    Interrupted rebuilds under mass-restore load corrupt V2/SPDK replica metadata
    (upstream [#13315](https://github.com/longhorn/longhorn/issues/13315),
    [#13314](https://github.com/longhorn/longhorn/issues/13314)). Stay on V1.

---

## Before a planned rebuild { #pre-nuke-checklist }

Do not destroy the cluster until every box is checked. The restore reads from
each of these.

- [ ] GitHub is reachable, and the revision you rebuild from is pushed. Argo CD
      pulls from origin, not from your working tree.
- [ ] GHCR image pulls work.
- [ ] 1Password is reachable. The Connect token is valid, and you can get it from
      outside the cluster.
- [ ] The Cloudflare token is valid, and you can get it from outside the cluster.
- [ ] The RustFS S3 endpoint is reachable, the access key is registered on the
      RustFS server, and Kopia can authenticate. A key that RustFS does not know
      blocks every restore, even when Git is correct.
- [ ] The Talos secrets and the Omni machine configs are available outside the cluster.
- [ ] The private Docker Hub patch, the in-cluster registry images, and any data
      you protect by hand are saved outside the cluster.
- [ ] The backups are fresh. Each PVC with a backup has a recent `Succeeded`
      `Snapshot` that you accept as the restore point. Each app goes back to
      exactly that backup. Check the newest `Snapshot` per source across
      namespaces: `kubectl get snapshot -A`. Check that no `SnapshotSchedule` is
      stuck: `kubectl get snapshotschedule -A`. To make a fresh backup now, run
      `kubectl kopiur snapshot now --policy <name> -n <ns>` (CLI ≥0.5.1, krew).
- [ ] Every PVC that you expect to restore has at least one `Succeeded`
      `Snapshot`. With `onMissingSnapshot: Continue`, kopiur binds a PVC that
      has no backup as an empty volume and starts backups from there.
- [ ] The restore canary is green, with a recent `last-drill-result=pass`.
- [ ] Every Proxmox storage that the machine classes select exists on its host
      (`pvesm status`). This includes `tr-sda-vmstore` on the Threadripper. A
      reinstalled host loses it. See the
      [disk map](domains/storage/disk-map.md#rebuild-prerequisites).

## Check the Talos template { #talos-114-rebuild }

These facts explain the cluster template. Read them before you change the
template or check the disks of new machines.

Check the [cluster template](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/cluster-template/cluster-template-prod-v2.yaml) for the Talos and Kubernetes versions.
It pins Talos 1.15.0 and Kubernetes 1.38.0. Compare both with `kubectl get nodes -o wide` before planning a rebuild.

The template uses separate configuration documents for the kubelet and control plane.
Keep `.machine.kubelet` out of the template. Talos 1.14
[rejects it next to a `KubeletConfig`](https://github.com/siderolabs/talos/blob/v1.14.1/pkg/machinery/config/types/k8s/kubelet.go#L163),
and Omni adds a `KubeletConfig` on every Kubernetes upgrade.

Longhorn needs no kubelet bind mount. Its data disks are user volumes under
`/var/mnt`, and Talos already exposes that path to the kubelet.

The GPU worker uses exact disk sizes to distinguish its data volumes. Check these allocations.

| Machine | Disk layout |
|---|---|
| Control plane | **32 GiB ETCD + 64 GiB EPHEMERAL** inside its 100 GiB disk |
| GPU worker | **16 GiB boot + 434 GiB EPHEMERAL** on NVMe0, so that Omni selects the boot disk |
| GPU worker data | Model, flash, and bulk allocations stay at 450, 440, and 800 GiB |

Check the disks and the mount paths before you restore data:

```bash
talosctl get disks
talosctl get volumestatus
talosctl get mountstatus
```

Check the [trim schedule](domains/storage/disk-writes.md) and keep the default mount settings. The Talos 1.14 test
[keeps `/var` executable](https://github.com/siderolabs/talos/blob/v1.14.0/internal/app/machined/pkg/controllers/block/internal/volumes/volumeconfig/system_volumes_test.go#L837),
so Longhorn V1 needs no `secure: false` setting.

## Rebuild sequence

Follow [Rebuild and bootstrap](https://github.com/mitchross/talos-argocd-proxmox#rebuild-and-bootstrap) for commands. Use this list to verify each stage.

!!! danger "Confirm the target before deleting anything"
    For a planned rebuild, get approval and complete the [preflight checklist](#pre-nuke-checklist).
    If the cluster is already gone, skip deletion. Verify the external dependencies before rebuilding.

1. Delete the cluster with `omnictl cluster delete`.
   Expected result: the machines drain, and the VMs are gone in Proxmox.
2. Apply the machine classes with `omnictl apply`. Then validate and sync the
   cluster template.
   Expected result: Omni holds the current machine classes and template.
3. Wait for the machines to provision from the template.
   Expected result: the nodes join the cluster.
4. Install the Gateway API CRDs.
5. Seed the Cilium CNI.
   Expected result: the nodes reach `Ready`.
6. Check cross-node pod networking. See
   [the gate below](#check-cross-node-pod-networking-before-you-bootstrap).
   Expected result: every node shows `1/1` under `Node` and `Endpoints`.
7. Seed the 1Password credentials.
8. Run `bootstrap-argocd.sh`.
   Expected result: Argo CD starts and the sync waves begin.
9. Wait for the sync waves. They install Cilium management, then Longhorn, then
   kopiur, then the database support.
10. Wait for the generated apps. Each PVC with a backup fills through
    restore-before-bind.
    Expected result: each PVC goes from `Pending` to `Bound`.
11. Confirm that the restored `longhorn` volumes reach two healthy replicas.
12. Verify app reads and writes, credentials, and fresh backups. Use
    [post-restore acceptance](#post-restore-acceptance).

!!! warning "Do not skip steps 5 and 7"
    `bootstrap-argocd.sh` assumes both seeds. Without the Cilium seed, the
    cluster has no CNI and the nodes stay `NotReady`. Without the 1Password
    seed, External Secrets cannot start.

### Apply machine classes and the template before machines provision

Omni stores the machine classes and the cluster template as its own copies.
Apply and sync them before the machines provision. Otherwise Omni builds the
VMs from the old copies, and you must provision them again.

A changed MachineClass does not resize or replace a VM that already exists. The
new virtual hardware applies only after a replacement or a full rebuild.

### Check cross-node pod networking before you bootstrap

Run this check after the Cilium install and before `bootstrap-argocd.sh`.

```bash
kubectl -n kube-system exec ds/cilium -c cilium-agent -- cilium-health status
```

Expected result: every node reports `1/1` under both `Node` and `Endpoints`.

A node in `Ready` proves only that its kubelet reaches the API server. It does
not prove that pods on different nodes reach each other. A rebuild brings new
VMs, new NICs, and new placement, so the two can differ.

`Node 1/1` with `Endpoints 0/1` means the node answers at its host IP while the
pod network to it is broken. `kubectl get nodes` and ICMP both pass in that
state.

Do not run `bootstrap-argocd.sh` while any node shows `Endpoints 0/1`. The sync
waves wait for pod readiness, and a broken pod network does not change pod
readiness. The waves continue, and the failures appear much later as unrelated
apps that wait for missing Secrets. Fix the network first.

### Bootstrap rules

- Install CRDs first, controllers second, custom resources third.
- Do not make observability a core dependency. Core apps must start without
  Prometheus. `kube-prometheus-stack` is the only owner of the
  `monitoring.coreos.com` CRDs.
- Do not raise the Longhorn replica rebuild limit during the bootstrap. It stays
  at 2 per node (`infrastructure/storage/longhorn/node-failure-settings.yaml`).
  A mass restore already loads the shared hardware fully.
- Do not rename an Argo CD Application during a rebuild. A rename needs its own
  ownership and finalizer migration. Deleting the old Application can prune the
  resources it owns.

The root sync uses these waves. Applications that an ApplicationSet generates sync independently.
Check that each dependency is ready before you rely on it.

| Sync wave | What arrives | Path |
|---|---|---|
| 2 | The kopiur operator: CRDs, operator, webhook | `infrastructure/backup/kopiur-operator/` |
| 3 | The kopiur configuration: namespace, `ClusterRepository cluster-kopia` on RustFS `s3://kopiur`, and the `ClusterExternalSecret` that copies the credentials | `infrastructure/backup/kopiur/` |
| 4 | Shared database infrastructure | `infrastructure/controllers/argocd/apps/appsets/database-appset.yaml` |
| 6 | The workload ApplicationSet discovers apps and their per-volume backup rules | `infrastructure/controllers/argocd/apps/appsets/my-apps-appset.yaml` |

For each protected claim, check its `SnapshotPolicy`, `SnapshotSchedule` and `Restore`.
Confirm that the app namespace has the label `kopiur.home-operations.com/repo: cluster-kopia`.

## What to expect while the data restores

### Normal behavior

- Argo CD recreates each PVC from Git with a `dataSourceRef` that points at the
  `Restore` named `<pvc>-restore`. Kubernetes does not bind a PVC with that
  reference. The PVC stays `Pending` until the kopiur mover has copied the
  newest backup into it. Then it binds with the data, and the pod starts. The
  full flow is in
  [how kopiur backup and restore work, section 4](domains/storage/kopiur-backup-architecture.md#4-restore-before-bind-flow-the-dr-magic).
- If the Kopia repository is unreachable, the PVC stays `Pending` and kopiur
  retries. kopiur raises the backend error before the `onMissingSnapshot`
  decision, so the PVC never binds empty during an outage.
- A PVC binds empty in one case only: the repository is reachable and holds no
  backup for it (`onMissingSnapshot: Continue`). That is the reason for the
  `Snapshot` check in the preflight checklist.
- Earlier rebuilds of about 24 PVCs took about an hour. The app count, the data
  size, the placement, and the storage load have changed since. Use the number
  as a reference, not as a recovery-time promise.
- A few movers can report "volume is currently attached to a different node"
  while Jobs recreate their pods. Longhorn clears these attach conflicts. The
  last ones finish when the load drops.

### Watch the control plane

A burst of restores can raise etcd fsync latency. The symptoms are API
readiness failures and leader-election failures. Watch for them during the
restore. If they continue, investigate storage latency and node health. Do not
assume that every API failure comes from restore load.

### Signs of a real problem

Watch the kopiur objects in a namespace with this command:

```bash
kubectl -n <ns> get snapshotpolicy,snapshotschedule,restore,snapshot
```

These states need action:

- A kopiur mover Job is `Failed`.
- A `Restore` never fills its PVC. The PVC is still `Pending` long after you
  confirmed that the Kopia repository is reachable.
- A `Snapshot` stays in an error state.

### Fix: a `Restore` is `Failed`

A `Failed` `Restore` stays failed. kopiur does not retry it. No spec change and
no Argo CD sync resets it.

One cause is a mover pod that stays Unschedulable longer than
`failurePolicy.podStartupDeadlineSeconds`. kopiur then fails the `Restore` with
reason `MoverPodWedged`. An infrastructure outage during the restore can fail
every `Restore` at once.

Check one failed object and its claim. Replace `<ns>`, `<name>` and `<pvc>` with the affected names.

```bash
kubectl -n <ns> describe restore <name>
kubectl -n <ns> get pvc <pvc>
kubectl -n <ns> get snapshot --sort-by=.metadata.creationTimestamp
```

!!! warning "Confirm the recovery point before retrying"
    Fix the failure first. Confirm that Argo CD owns the failed `Restore` and the claim is still `Pending`.
    Verify the newest matching backup. Get approval to retry this object only. Stop if the claim has bound.

```bash
kubectl -n <ns> delete restore <name>
kubectl -n <ns> get restore <name>
```

Argo CD recreates the object. Check the [selected backup and app data](#post-restore-acceptance) before resuming writes.

### Fix: a `Restore` in a privileged-mover namespace stays blocked

This applies to namespaces that carry the `privileged-movers` annotation, for
example home-assistant, tubesync, and nginx-example. When such a namespace and
its kopiur objects arrive together, kopiur can miss the annotation (upstream
kopiur #194). A cluster rebuild has exactly that timing. The `Restore` then
shows `MoverPermitted=False` until kopiur checks again after about 5 minutes.

If a `Restore` stays blocked well past 5 minutes, change its metadata to trigger
a new check:

```bash
kubectl -n <ns> annotate restore <name> kopiur.home-operations.com/kick="$(date +%s)"
```

Any metadata change that has no other effect works the same way.

## In-cluster registry and Gitea Actions

`registry.vanillax.me` is a container registry that runs in the cluster, in the
namespace `container-registry`. Its `registry` PVC has a daily backup at 03:41,
so a rebuild restores the images through restore-before-bind. Images pushed
after the newest backup are missing until you build them again.

### 1. Check the registry catalog

Run the check inside the registry pod:

```bash
kubectl exec -n container-registry deploy/registry -- \
  wget -qO- http://127.0.0.1:5000/v2/_catalog
```

Expected result: the catalog lists the repositories that the manifests in Git
use as `image: registry.vanillax.me/...`.

If the catalog is empty, the PVC had no backup or it bound empty. The workloads
that use those images then show `ImagePullBackOff` until the images exist again.
To rebuild an image, start its Gitea Actions workflow when the runner is back.

With an empty registry, a workflow starts again at its lowest version number.
Check that the tag it pushes matches the tag that Git pins.

### 2. Bring the Gitea Actions runner online

Restore Gitea first. The runner needs `Secret/gitea-actions/act-runner-token`.
Git declares it as an ExternalSecret, and 1Password stores the token:

- vault: `homelab-prod`
- item: `gitea-actions`
- field: `act_runner_token`

Generate or rotate the token from the restored Gitea pod:

```bash
kubectl exec -n gitea deploy/gitea -- gitea actions generate-runner-token
```

Store the new token in the 1Password field above.

If 1Password does not have the new token yet, patch the Secret by hand to start
the runner:

```bash
TOKEN="$(kubectl exec -n gitea deploy/gitea -- \
  gitea actions generate-runner-token | tail -n 1 | tr -d '\r\n')"
kubectl create secret generic act-runner-token \
  -n gitea-actions \
  --from-literal=token="$TOKEN" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl rollout restart -n gitea-actions statefulset/gitea-ci-runner
kubectl logs -n gitea-actions gitea-ci-runner-0 -c runner --tail=50
kubectl logs -n gitea-actions gitea-ci-runner-1 -c runner --tail=50
```

Expected result: each of the two runners (`gitea-ci-runner-0`, `gitea-ci-runner-1`) logs
this line:

```text
runner: gitea-ci-runner-0 ... declare successfully
```

### 3. If a pod does not schedule

An `Insufficient cpu` scheduling event means that the pod's requests are larger
than the free allocatable CPU on every eligible node. Low CPU use on the host
does not make a pod schedulable. Check affinity, taints, and requests across the
eligible nodes:

```bash
kubectl describe node <eligible-node> \
  | sed -n '/Allocated resources:/,/Events:/p'
kubectl top nodes
```

## Post-restore acceptance

![The latest successful backup contains the earlier writes. Later writes are absent after recovery.](assets/figures/timing.svg)
![After a successful restore, check the pod, then read familiar application data. A running container alone cannot confirm the contents.](assets/figures/verify.svg)

Check which backup each `Restore` selected. Replace `<ns>` with one application namespace.

```bash
kubectl -n <ns> get restore -o custom-columns='NAME:.metadata.name,PHASE:.status.phase,RESULT:.status.resolved.resolution,BACKUP:.status.resolved.kopiaSnapshotID'
```

`Completed` can mean `NoSnapshot`. If you expected existing data, stop writes and investigate any missing or unexpected backup ID.
For a fresh install, an empty volume can be correct. Record all four checks with evidence from the live cluster.

1. **Restore contract.** Every PVC with a backup is `Bound` through its
   `Restore`, and none is `Pending`. The first `Snapshot` after the restore
   reaches `Succeeded` for each source. Check per namespace:
   `kubectl -n <ns> get pvc,restore,snapshot`.
2. **Exemption hygiene.** Every backup-exempt PVC is bound and still carries the
   annotation `storage.vanillax.dev/backup-exempt-reason`. Count the exempt PVCs
   as well as the PVCs with a backup, or a missing exempt PVC stays unnoticed.
   The expected exempt set includes the standalone Redis.
3. **Application recovery.** A `Bound` PVC is necessary but not enough. Make
   these checks:
    - Postgres accepts authenticated connections.
    - Each app reads existing data and completes a normal write.
    - Gitea reads a known repository and its database.
    - Paperless retrieves an existing document.
    - Temporal completes a new workflow or timer.
    - For an app with separate file and database PVCs, both restore points
      describe compatible data.
    - Compare the restored credentials with 1Password before you treat an
      authentication failure as data corruption.
    - Restore the rustpit rules Secret from 1Password before anyone edits
      rules in its console. See
      [rules backup and restore](domains/networking/rustpit.md#rules-backup-and-restore).
4. **Second replicas.** Restored `longhorn` and `longhorn-wired-ha` volumes get
   two replicas from their StorageClass. Confirm that they reach `2 healthy`. See
   [two copies for data that can't be re-created](storage-architecture.md#two-copies-for-data-that-cant-be-re-created).

---

## The restore canary

An acceptance check proves the restore at one moment. The restore canary lets
you repeat the proof on a test volume, without touching production PVCs.

`my-apps/system/restore-canary/` runs the real restore path on its own PVC. Its
stub `kopiur/restore-canary-data.yaml` holds the `SnapshotPolicy`, the
`SnapshotSchedule`, and the `Restore`. The PVC's `dataSourceRef` points at the
`Restore`.

Two things run automatically. The `SnapshotSchedule` makes a daily backup. A
weekly quick verification checks the blobs in the Kopia repository. Neither one
proves a restore. Only the drill does. A monthly Hermes cron job
(`restore-canary-drill`, 10:00 on the 3rd) runs it with
`my-apps/ai/hermes/cron/restore-canary-drill.py`, scoped to the
namespace `restore-canary` only. Run the same script by hand to drill now.

### Run the drill

!!! warning "This drill deletes test storage"
    Confirm the cluster, the `restore-canary` namespace and the `restore-canary-data` claim.
    Stop if another drill is running or any target differs.

```
sentinel (new UID + sha256) → forced kopiur Snapshot
→ delete the canary PVC AND restore-canary-data-restore
→ Git/Argo recreate both → Restore re-resolves to the new snapshot
→ kopiur populator restore → byte-identical verification
```

1. Write a sentinel file with a new UID to the canary PVC. Record its sha256 hash.
2. Force a backup and wait until the `Snapshot` is `Succeeded`.
3. Delete the canary PVC and the `Restore` named `restore-canary-data-restore`.
4. Let Argo CD recreate both. The new `Restore` selects the new backup, and the
   kopiur mover fills the PVC.
5. Check the pin (see below).
6. Compare the restored sentinel with the recorded hash. They must be identical.
7. Record the result in the `restore-canary.vanillax.dev/last-drill-*`
   annotations on the namespace.

The canary
[README](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/system/restore-canary/README.md)
repeats these rules. Destructive actions apply only to the namespace
`restore-canary` and the PVC `restore-canary-data`.

!!! danger "Delete the `Restore` too, or the drill is invalid"
    A `Restore` selects its backup once, when it is created, and never selects
    again. `status.resolved` is pinned, and `offset: 0` means "latest at
    creation", not "latest now". If you delete only the PVC, the mover copies
    the backup that the `Restore` pinned on first use. The drill then reports
    `RestoreSucceeded` against old data, whether backups work or not.

### Check the pin before the bytes

```
kubectl -n restore-canary get restore restore-canary-data-restore \
  -o jsonpath='{.status.resolved.pinnedAt} {.status.resolved.kopiaSnapshotID}'
```

Expected result: `pinnedAt` is newer than the backup you forced in step 2.

A healthy drill moves the PVC from `Pending` to `Restoring` to `Bound`. A PVC
that binds at once did not run the mover. The reason `TargetAlreadyBound` means
that the `Restore` did nothing because the PVC still existed.

### What the drill proves

A passing drill proves the whole chain: the Git render, the kopiur object
references, the Kopia upload and download, and restore-before-bind. It checks
data integrity by hash.

The drill does not prove that older backups restore, or that an app accepts its
restored data. Test those separately when they matter.

Treat a missing or old `last-drill-*` annotation as "restore not recently
proven", even when the backups and the quick verification are green. The
drill script deletes only `restore-canary-data` and `restore-canary-data-restore`
in the namespace `restore-canary`, and records a fail with its reason when any
step fails. The Hermes `alertmanager-watch` job runs
`restore-canary-drill.py --check` once a day and opens one Kanban card per
month when the last drill failed or is older than 35 days.

## Failure-mode catalog

The [common failure modes table](storage-architecture.md#common-failure-modes)
has the fixes for stale CSI attachments, read-only filesystems, stuck clone
PVCs, and resources stuck on a finalizer.
