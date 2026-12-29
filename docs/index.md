---
hide:
  - navigation
  - toc
---

# How this homelab rebuilds itself { #the-big-picture }

**Argo CD** rebuilds apps on Talos Linux. **kopiur** recovers data from backups.

## What comes back? { #the-one-idea }

A volume claim (PVC) asks for storage. Choose a backup state to see if the app can start.

<div class="restore-lab" markdown="1">

![The Git repo supplies app definitions. The vault supplies credentials. The off-cluster Kopia repository holds protected data.](assets/figures/survivors.svg)

| Kopia repository | Volume claim | Result |
|---|---|---|
| Backup found | ![A mover copies the backup into the waiting volume before it binds.](assets/figures/restore.svg) | The mover copies data from the backup into the volume before the app starts. |
| No matching backup | ![The repository responds but has no matching backup. Continue allows an empty volume.](assets/figures/empty.svg) | The repository responds. `onMissingSnapshot: Continue` allows an empty volume. Stop if you expected data. |
| Unreachable | ![A repository error leaves the volume claim pending. The pod waits for a successful retry.](assets/figures/pending.svg) | The claim stays `Pending`. The app waits while kopiur retries. |

</div>

Before a rebuild, [verify the backups](disaster-recovery.md#pre-nuke-checklist). A missing backup can leave the app with an empty volume.

<details markdown="1">
<summary>Trace one real volume</summary>

A protected claim refers to a `Restore` object. It tells kopiur to check the Kopia repository before the volume binds.
The [Karakeep claim](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/knowledge/karakeep/meilisearch/pvc-meilisearch.yaml)
points to a [`Restore`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/knowledge/karakeep/kopiur/meilisearch-pvc.yaml).
The [shared component](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/common/kopiur-backup/kustomization.yaml) sets the missing-backup rule.

[Try a wipe in the browser](kopiur-playground.md) or [follow the Karakeep course](learn/course.md).

</details>

## Where to start

[Learn the system](easy-guide.md) · [Open the recovery runbook](disaster-recovery.md) · [Get AI context](ai-context.md) · [See the platform map](assets/platform-overview.svg)

## How does a machine join? { #the-stack }

Omni provisions Talos Linux on virtual machines and physical hosts. Proxmox runs the virtual machines shown here.

![Omni requests a Proxmox VM through a provider. Talos runs inside the VM.](assets/figures/virtual.svg)
![The Pi serves the network boot files. The machine loads Talos in RAM, joins Omni and installs Talos after template sync.](assets/figures/bare-metal.svg)

[Open the rack](https://homelab.vanillax.me/#rack) · [Find a machine](https://homelab.vanillax.me/#inventory) · [Check source reports](inventory/index.md#reports-and-procedures) · [Trace a packet](domains/networking/topology.md) · [Check pod placement](domains/scheduling/vpa-and-topology.md)

## How does Git start an app? { #what-is-in-each-section }

Argo CD uses an ApplicationSet to generate one `Application` for each matching folder. The root sets the order for its direct children.

![The my-apps ApplicationSet matches Karakeep and generates the my-apps-karakeep Application. It excludes the common folder and archives.](assets/figures/discovery.svg)
![The root orders entrypoints, including the workload ApplicationSet. Its generated Applications reconcile independently.](assets/figures/waves.svg)

[Follow a deployment](domains/argocd/argocd.md) · [Explore sync waves](domains/argocd/argocd.md#current-wave-ordering) · [Check a risky change](domains/argocd/gitops-risk-check.md)

## Which copy survives?

Longhorn keeps live copies inside the cluster. For a protected Longhorn volume, kopiur uploads a backup to RustFS on TrueNAS.

![The default longhorn class requests two live replicas on separate nodes. These copies belong to the same cluster.](assets/figures/replicas.svg)
![For protected Longhorn data, the mover reads the CSI snapshot through a temporary volume. The backup reaches the Kopia repository on RustFS.](assets/figures/backup.svg)

[Choose storage](domains/storage/storage-tiers.md) · [Find a disk](domains/storage/disk-map.md) · [Add a backup](domains/storage/kopiur-backup-architecture.md) · [Run Postgres](domains/postgres/run-postgres-plain-english.md)

## Where do model requests go?

Bifrost routes local requests by model. If the model is busy, requests wait or fail.

![Open WebUI sends a Muse request through Bifrost to llama-server on the RTX 3090.](assets/figures/chat.svg)
![Hindsight sends reflection through Bifrost to Muse on the RTX 3090 and extraction to Cascade-3 on the RX 6800.](assets/figures/memory.svg)

[Explore local AI](domains/ai-gpu/index.md) · [Choose an agent](domains/ai-gpu/pi-agent-local-dev.md) · [Read the model catalog](domains/ai-gpu/model-catalog.md)

## Copy a pattern from this lab

Start with the [adoption guide](easy-guide.md#part-8-i-just-want-to-try-kopiur-the-adoption-ladder).
Use your own hostnames, image tags and 1Password items.

[Glossary](glossary.md) · [Browse the Git repo](https://github.com/mitchross/talos-argocd-proxmox) · [Read the writing guide](documentation-standard.md)
