# Talos, Argo CD and Proxmox

![Talos version](https://kromgo.vanillax.me/badges/talos_version) ![Kubernetes version](https://kromgo.vanillax.me/badges/kubernetes_version) ![Healthy Argo CD apps](https://kromgo.vanillax.me/badges/argocd_apps)

My Kubernetes homelab spans four mini PCs and virtual machines on Proxmox and TrueNAS. Omni installs Talos Linux on each node. Argo CD keeps the apps in sync with this repo.

[Read the docs](https://mitchross.github.io/talos-argocd-proxmox/) · [View the rack](https://homelab.vanillax.me/#rack) · [Bootstrap this lab](#rebuild-and-bootstrap)

## Quick start

New to Kubernetes? [Follow the beginner's guide](https://mitchross.github.io/talos-argocd-proxmox/easy-guide/) or [try a restore in your browser](https://mitchross.github.io/talos-argocd-proxmox/kopiur-playground/).

To inspect Karakeep's storage settings locally, run these commands with Git, `kubectl` and `grep`. No cluster or credentials are required.

```sh
git clone --depth 1 https://github.com/mitchross/talos-argocd-proxmox.git
cd talos-argocd-proxmox
kubectl kustomize my-apps/knowledge/karakeep | grep -A 3 'dataSourceRef:'
```

Look for `data-pvc-restore` and `meilisearch-pvc-restore`. They tell Kubernetes how to restore the bookmarks and search index.

To build your own cluster, follow the [Omni and Proxmox quick start](https://github.com/mitchross/sidero-omni-talos-proxmox-starter#quick-start).

<a name="backup-system"></a>

## How does a bookmark survive a rebuild?

![Argo CD deploys Karakeep from Git. With a matching Kopia backup, kopiur restores the files that Karakeep reads at /data.](docs/assets/karakeep-recovery.svg)

Karakeep, my bookmark manager, saves its data on a [storage volume](my-apps/knowledge/karakeep/karakeep/pvc-data.yaml). Git stores the [instructions for running Karakeep](my-apps/knowledge/karakeep/).

During a rebuild, [kopiur](my-apps/knowledge/karakeep/kopiur/data-pvc.yaml) restores the latest matching backup before Karakeep starts. If it cannot reach the backup repository, the app waits. If the repository has no matching backup, Karakeep can start empty.

[Follow one bookmark through a rebuild](https://mitchross.github.io/talos-argocd-proxmox/learn/backups-course/).

## Explore the lab

| Question | Guide | Files |
| --- | --- | --- |
| How does a folder become an app? | [Argo CD](https://mitchross.github.io/talos-argocd-proxmox/domains/argocd/argocd/) | [App discovery](infrastructure/controllers/argocd/apps/appsets/my-apps-appset.yaml) |
| How does traffic reach a pod? | [Network map](https://mitchross.github.io/talos-argocd-proxmox/domains/networking/topology/) | [Cilium](infrastructure/networking/cilium/) |
| Where do backups go? | [Storage and recovery](https://mitchross.github.io/talos-argocd-proxmox/domains/storage/kopiur-backup-architecture/) | [Backup rules](my-apps/common/kopiur-backup/) |
| Which GPU runs my model? | [AI routes](https://mitchross.github.io/talos-argocd-proxmox/learn/model-routes/) | [AI apps](my-apps/ai/) |

<details>
<summary>Cluster status, GPUs and power</summary>

![Cluster age](https://kromgo.vanillax.me/badges/cluster_age) ![Nodes](https://kromgo.vanillax.me/badges/nodes) ![Pods](https://kromgo.vanillax.me/badges/pods) ![CPU use](https://kromgo.vanillax.me/badges/cpu) ![Memory use](https://kromgo.vanillax.me/badges/memory) ![Firing alerts](https://kromgo.vanillax.me/badges/alerts)

![Radar data age](https://kromgo.vanillax.me/badges/radar_age) ![Hermes tokens](https://kromgo.vanillax.me/badges/hermes_tokens) ![Local LLM tokens in 7 days](https://kromgo.vanillax.me/badges/local_llm_tokens)

![RTX 3090 temperature](https://kromgo.vanillax.me/badges/gpu_temp) ![Solar energy made](https://kromgo.vanillax.me/badges/solar_total) ![Solar battery level](https://kromgo.vanillax.me/badges/solar_battery)

</details>

<a name="hardware"></a>

<details>
<summary>Hardware</summary>

| Host | Role |
| --- | --- |
| HP ProDesk SFF | Proxmox runs one control plane and one worker. |
| Threadripper | Proxmox passes an RTX 3090 and an RX 6800 to the GPU worker. |
| HP Micro | Proxmox runs a worker in the solar-powered shed. |
| Dell Pro Micro, two HP Elite Minis and ASUS NUC 13 Pro | Four workers run Talos directly on the hardware. |
| TrueNAS DL360 | Runs a worker VM and hosts the backup repository outside Kubernetes. |

[Device inventory](https://homelab.vanillax.me/#inventory) · [Disk map](https://mitchross.github.io/talos-argocd-proxmox/domains/storage/disk-map/) · [Power use](https://homelab.vanillax.me/#inventory/power)

</details>

<a name="3-authenticate-and-get-cluster-access"></a>
<a name="cluster-access-omni-service-account"></a>

## Rebuild and bootstrap

**A rebuild deletes cluster data.** Complete the [recovery checklist](https://mitchross.github.io/talos-argocd-proxmox/disaster-recovery/#pre-nuke-checklist) before using the [bootstrap runbook](docs/cluster-bootstrap.md).

1. Check the [prerequisites](docs/cluster-bootstrap.md#prerequisites), provision Talos and [confirm cluster access](docs/cluster-bootstrap.md#3-authenticate-and-get-cluster-access).
2. Install the [Gateway API definitions](docs/cluster-bootstrap.md#4-install-gateway-api-definitions) and [Cilium (step 5)](docs/cluster-bootstrap.md#5-install-cilium). Check connectivity between pods.
3. [Connect 1Password](docs/cluster-bootstrap.md#6-connect-the-secrets-controllers) before you [bootstrap Argo CD](docs/cluster-bootstrap.md#7-bootstrap-argo-cd).
4. [Verify recovery](https://mitchross.github.io/talos-argocd-proxmox/disaster-recovery/#post-restore-acceptance) with a known bookmark and a fresh backup.

## Contributing

Read the [project conventions](CLAUDE.md). Open a pull request from a feature branch.

## License

MIT License
