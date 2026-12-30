# Glossary

Use this page to read a diagram or interpret a status message. Start with the objects that run one app.

## Kubernetes basics

| Term | What it does here |
|---|---|
| Cluster | A group of machines that Kubernetes manages together. |
| Node | One physical or virtual machine in the cluster. Talos is its operating system. |
| Namespace | Groups related Kubernetes objects. Check it before you run a command. |
| Pod | Runs one or more containers together on a node. A replacement pod can run on a different node. |
| Deployment | Describes the pods an app needs. Kubernetes replaces missing pods to reach that state. |
| Controller | Compares the current state with the requested state and acts on differences. |
| Manifest | A file that describes a Kubernetes object, usually in YAML. |
| Custom resource definition (CRD) | Teaches Kubernetes a new object type, such as `Restore`. A controller acts on objects of that type. |
| Persistent volume claim (PVC) | An app's request for storage. A `Bound` claim has a volume, which can still be empty. |
| Persistent volume (PV) | The storage that Kubernetes assigns to a claim. Check its reclaim policy before deleting the claim. |
| StorageClass | Selects how Kubernetes creates a volume. A Longhorn replica is one live copy of the volume. |
| Service | Gives clients a stable way to reach a set of pods. A Gateway can route outside requests to a Service. |

[Follow one app](easy-guide.md) · [See backup terms](#backup-and-restore) · [See GitOps terms](#gitops)

## Rules

1. Use the word in the Term column exactly. Do not switch to a synonym.
2. When you mean the thing in the "Not this" column, use the name given there.
3. Write a Kubernetes kind in code style (`Restore`, `Snapshot`) when you mean
   the object and not the idea.

## Backup and restore

| Term | Means | Not this. Say instead |
|---|---|---|
| **backup** | A kopiur `Snapshot` upload of one PVC to the Kopia repository | A Longhorn or CSI snapshot. Say **CSI snapshot** |
| **CSI snapshot** | The point-in-time `VolumeSnapshot` (through the Container Storage Interface, using `longhorn-snapclass`) that the mover reads from | A backup; it stays in the cluster |
| **`Snapshot`** | The kopiur object that records one backup run; it should reach `Succeeded` | A `VolumeSnapshot`. Say **CSI snapshot** |
| **Kopia repository** | The encrypted backup store that `ClusterRepository cluster-kopia` points at, on RustFS `s3://kopiur` | The Git repo. Say **Git repo** |
| **mover** | The Job that kopiur starts to copy data to or from the Kopia repository; it runs as the data owner uid:gid | The kopiur operator itself |
| **`Restore`** | The kopiur object that a PVC's `dataSourceRef` points at; it fills an empty PVC before it binds | A hand-run recovery. Say **manual recovery** |
| **restore-before-bind** | The PVC stays `Pending` until the restore mover finishes, then it binds with the data in place | Restoring into a running app |
| **stub** | The per-PVC file `kopiur/<pvc>.yaml`: `SnapshotPolicy`, `SnapshotSchedule`, and `Restore` with the per-PVC values | The shared `kopiur-backup` Kustomize component |
| **backup-exempt** | A PVC labelled to have no backup, with the reason in `storage.vanillax.dev/backup-exempt-reason` | A PVC that is simply missing its stub |
| **restore canary** | `my-apps/system/restore-canary/`, which runs the real restore path on a test volume | Any other restore test |

## GitOps

| Term | Means | Not this. Say instead |
|---|---|---|
| **Git repo** | This repository: the desired state | The Kopia repository |
| **ApplicationSet** | Generates Applications from rules such as matching directory paths | A guarantee that the generated apps are ready |
| **Application** | An Argo CD `Application`; one per discovered directory | The workload it deploys. Say **app** |
| **app** | The workload (Deployments, PVCs, routes) in one directory | The Argo CD object. Say **Application** |
| **sync** | Argo CD applies Git's desired state to the cluster | A backup or data copy |
| **sync wave** | The order number on a root entrypoint (0–6) | An Argo CD sync of one Application |
| **Synced** | Argo CD status: live objects match Git | Healthy, which is a separate status |

## Policies

The word "policy" alone can mean three things here. Name the kind.

| Say | Means |
|---|---|
| **`SnapshotPolicy`** | kopiur: what to back up, retention, mover uid:gid |
| **NetworkPolicy** | Cilium/Kubernetes traffic rules |
| **lifecycle policy** | RustFS bucket expiry rules in `infrastructure/backup/rustfs-lifecycle/` |

## Related

- [Kopiur backup architecture](domains/storage/kopiur-backup-architecture.md) owns the backup and restore flow.
- [Root entrypoints and sync waves](domains/argocd/entrypoints.md) owns wave order.
- [How these docs are written](documentation-standard.md) owns the writing rules.
