---
hide:
  - navigation
  - toc
---

# How this homelab rebuilds itself { #the-big-picture }

This lab runs apps on Kubernetes. **Argo CD** reads Git to rebuild each app. **kopiur** checks for a backup before a protected volume opens.

[New to Kubernetes](easy-guide.md) · [Check a running app](domains/argocd/argocd.md) · [Review a change](domains/argocd/gitops-risk-check.md)

## What comes back? { #the-one-idea }

A persistent volume claim (PVC) asks for storage. Follow Karakeep's `data-pvc` through three backup checks in your browser.
Watch the middle column. A `Bound` claim can hold restored files or an empty volume.

<div class="restore-lab" markdown="1">

![The Git repo supplies app definitions. The vault supplies credentials. The off-cluster Kopia repository holds protected data.](assets/figures/survivors.svg)

| Kopia repository | Volume claim | Result |
|---|---|---|
| Backup found | ![A mover copies the backup into the waiting volume before it binds.](assets/figures/restore.svg) | The mover copies the selected backup before the claim binds. Open a bookmark you saved before that backup. |
| No matching backup | ![The repository responds but has no matching backup. Continue allows an empty volume.](assets/figures/empty.svg) | The repository responds. `onMissingSnapshot: Continue` allows an empty volume. Stop if you expected data. |
| Unreachable | ![A repository error leaves the volume claim pending. The pod waits for a successful retry.](assets/figures/pending.svg) | The claim stays `Pending`. The app waits while kopiur retries. |

</div>

Before a rebuild, [verify the backups](disaster-recovery.md#pre-nuke-checklist). A missing backup can leave the app with an empty volume.

<details markdown="1">
<summary>Trace one real volume</summary>

A protected claim refers to a `Restore` object. It tells kopiur to check the Kopia repository before the volume binds.
The [Karakeep claim](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/knowledge/karakeep/karakeep/pvc-data.yaml)
points to [`data-pvc-restore`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/knowledge/karakeep/kopiur/data-pvc.yaml).
The [shared component](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/common/kopiur-backup/kustomization.yaml) sets the missing-backup rule.

[Try a wipe in the browser](kopiur-playground.md) or [follow the Karakeep course](learn/course.md).

</details>

## Where to start

| Your goal | Start here | What to check |
|---|---|---|
| Learn without a cluster | [Follow one bookmark](learn/course.md), then [simulate a failure](kopiur-playground.md) | Can you explain when a volume starts empty? |
| Diagnose a problem | [Trace a connection](domains/networking/topology.md) or [check a database](domains/postgres/run-postgres-plain-english.md#check-that-a-database-is-healthy) | Which check fails first? |
| Change the cluster | [Compare Git revisions](domains/argocd/gitops-risk-check.md), then [check live state](domains/argocd/live-prerequisite-gate.md) | Did the controller apply the prerequisite change? |

For a real outage, open the [recovery runbook](disaster-recovery.md). For background, see the [platform map](assets/platform-overview.svg) or [agent context](ai-context.md).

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

[Follow one write](domains/storage/follow-one-write.md) · [Choose storage](domains/storage/storage-tiers.md) · [Find a disk](domains/storage/disk-map.md) · [Add a backup](domains/storage/kopiur-backup-architecture.md) · [Run Postgres](domains/postgres/run-postgres-plain-english.md)

## Where do model requests go?

Bifrost routes local requests by model. If the model is busy, requests wait or fail.

![Open WebUI sends a Muse request through Bifrost to llama-server on the RTX 3090.](assets/figures/chat.svg)
![Hindsight sends reflection through Bifrost to Muse on the RTX 3090 and extraction to Cascade-3 on the RX 6800.](assets/figures/memory.svg)

[See the illustrated routes](learn/model-routes/index.md) · [Explore local AI](domains/ai-gpu/index.md) · [Choose an agent](domains/ai-gpu/pi-agent-local-dev.md) · [Read the model catalog](domains/ai-gpu/model-catalog.md)

## Copy a pattern from this lab

Start with the [adoption guide](easy-guide.md#part-8-i-just-want-to-try-kopiur-the-adoption-ladder).
Use your own hostnames, image tags and 1Password items.

[Glossary](glossary.md) · [Browse the Git repo](https://github.com/mitchross/talos-argocd-proxmox) · [Read the writing guide](documentation-standard.md)
