# Talos, Argo CD and Proxmox

![Talos version](https://kromgo.vanillax.me/badges/talos_version) ![Kubernetes version](https://kromgo.vanillax.me/badges/kubernetes_version) ![Healthy Argo CD apps](https://kromgo.vanillax.me/badges/argocd_apps)

My Kubernetes homelab spans four mini PCs and virtual machines on Proxmox and TrueNAS. Omni installs Talos Linux on each node. Argo CD keeps the apps in sync with this repo.

[Read the docs](https://mitchross.github.io/talos-argocd-proxmox/) · [View the rack](https://homelab.vanillax.me/#rack)

## Quick start

Rebuilding `talos-prod-cluster-v2`? [Follow the eight steps below](#rebuild-and-bootstrap), starting with the backup checks.

New to Kubernetes? [Follow the beginner's guide](https://mitchross.github.io/talos-argocd-proxmox/easy-guide/) or [try a restore in your browser](https://mitchross.github.io/talos-argocd-proxmox/kopiur-playground/).

**Try it on your computer.** Find the two restore names for Karakeep, my bookmark manager. No cluster or credentials are required.

![Clone the repo and run kubectl kustomize locally to find the Restore names for bookmarks and the search index.](docs/assets/karakeep-quick-start.svg)

Run these commands with Git, `kubectl` and `grep`.

```sh
git clone --depth 1 https://github.com/mitchross/talos-argocd-proxmox.git
cd talos-argocd-proxmox
kubectl kustomize my-apps/knowledge/karakeep | grep -A 3 'dataSourceRef:'
```

Look for `data-pvc-restore` and `meilisearch-pvc-restore`. They tell Kubernetes how to restore the bookmarks and search index.

To build your own cluster, follow the [Omni and Proxmox quick start](https://github.com/mitchross/sidero-omni-talos-proxmox-starter#quick-start).

<a name="backup-system"></a>

## How does app data survive a rebuild?

Argo CD uses Git to redeploy the app. [kopiur](my-apps/knowledge/karakeep/kopiur/data-pvc.yaml) restores its data from a matching Kopia backup.

![Argo CD deploys Karakeep from Git. With a matching Kopia backup, kopiur restores the files that Karakeep reads at /data.](docs/assets/karakeep-recovery.svg)

For example, [Karakeep](my-apps/knowledge/karakeep/) saves bookmarks on a [storage volume](my-apps/knowledge/karakeep/karakeep/pvc-data.yaml). During a rebuild, kopiur restores the latest matching backup before Karakeep starts.

If kopiur cannot reach the backup repository, Karakeep waits. If the repository has no matching backup, Karakeep can start empty.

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

## Rebuild and bootstrap

<!-- --8<-- [start:bootstrap] -->
The active cluster is `talos-prod-cluster-v2`. Its [Omni template](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/cluster-template/cluster-template-prod-v2.yaml) specifies Talos 1.15.0 and Kubernetes 1.38.0.
Run the steps in order from the repository root. Stop at the first failed check.

> **A planned rebuild deletes Kubernetes objects and Longhorn volumes.**
> Get approval for the outage and data loss window. Complete the [recovery checklist](https://mitchross.github.io/talos-argocd-proxmox/disaster-recovery/#pre-nuke-checklist).
> If a backup is missing or unverified, stop.

[![Skip removal on a first install. Provision Talos, get access, install Gateway API and Cilium, seed secrets, start Argo CD and verify restored data.][bootstrap-map]][bootstrap-map]

[Prerequisites](#prerequisites) · [1. Remove](#1-remove-the-old-cluster) · [2. Talos](#2-apply-the-machine-classes-and-provision-talos) · [3. Access](#3-authenticate-and-get-cluster-access) · [4. Gateway API](#4-install-gateway-api-crds) · [5. Cilium](#5-install-cilium-cni) · [6. 1Password](#6-pre-seed-1password-secrets) · [7. Argo CD](#7-bootstrap-argo-cd) · [8. Verify](#8-verify-the-cluster-and-restored-data)

| Host | Talos nodes | How they join |
| --- | --- | --- |
| HP SFF in the house, wired | One control plane and one worker | Proxmox runs two VMs. |
| Threadripper | One GPU worker with 100 GiB of RAM | Proxmox passes both GPUs to the VM. |
| HP Micro in the shed | One worker | Proxmox connects through a Wi-Fi bridge. |
| Four mini PCs (one 800 GB Intel DC S3700 per HP Elite Mini for Piraeus) | `mini-pc-dell-ultra-worker`, `hp-elite-gen12`, `hp-elite-gen13` and `asus-nuc-gen13` | The Pi's [booter service](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/pi-services/booter/README.md) starts Talos over PXE. |
| TrueNAS | One VM, `truenas-worker-01` | The VM uses the same PXE service. |

Check the [template and disk layout](https://mitchross.github.io/talos-argocd-proxmox/disaster-recovery/#talos-114-rebuild) before provisioning.
Check the [fleet inventory](https://mitchross.github.io/talos-argocd-proxmox/inventory/) for measured capacity. A machine class describes the next VM that Omni provisions.
The running VM can have different resources.

### Prerequisites

- Keep Omni, DNS, the Proxmox providers, TrueNAS and the RustFS backup repository online.
  Check the [Omni setup](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/omni/README.md) and [provider configuration](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/proxmox-providers/docker-compose.yml).
- Use a reviewed checkout. Before deleting anything, recover the private `omni/cluster-template/patches/docker-hub-auth.yaml` from secure storage. Keep it out of Git.
- Use Bash. Install `omnictl`, `talosctl`, `kubectl`, `kustomize`, Helm, the Cilium CLI and the 1Password CLI.
- Match `omnictl` to the [Omni server release](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/omni/omni.env.example).
  Check [Talos and Kubernetes](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/cluster-template/cluster-template-prod-v2.yaml), [Cilium](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/networking/cilium/kustomization.yaml) and [Argo CD](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/controllers/argocd/kustomization.yaml) in Git.

#### Connect to Omni

Use an authorized Omni account. If the service account is missing, follow [service account setup](#omni-service-account).
Sign in to 1Password. Load the key in this shell without putting it in command history.

```bash
eval "$(op signin)"
export OMNI_ENDPOINT=https://omni.vanillax.me:443
OMNI_SERVICE_ACCOUNT_KEY="$(op read 'op://homelab-prod/talos-prod-sa/OMNI_SERVICE_ACCOUNT_KEY')"
export OMNI_SERVICE_ACCOUNT_KEY
omnictl get clusters
omnictl get machines
```

Confirm the endpoint and machine identities. Stop on any error.
With a service account key, `omnictl` ignores the endpoint in your local context.
Always set `OMNI_ENDPOINT` alongside `OMNI_SERVICE_ACCOUNT_KEY`. A missing endpoint can cause `invalid target address`.

Check for the private patch and the intended template revision.

```bash
if test -s omni/cluster-template/patches/docker-hub-auth.yaml; then
  echo "Private patch present"
else
  echo "STOP. The private patch is missing or empty."
fi
git status --short
git log -1 --oneline -- omni/cluster-template/cluster-template-prod-v2.yaml
```

Stop if the patch is missing, the checkout is stale or any local change affects the rebuild.

### 1. Remove the old cluster

Skip this step for a first installation or if the old cluster is already gone.

> **This deletes the cluster and removes disconnected machines from Omni.**
> Check the target against the approved rebuild plan. Confirm that you can restore the data before continuing.

Preview the deletion. Verify the cluster name and every affected machine.

```bash
omnictl cluster delete talos-prod-cluster-v2 --destroy-disconnected-machines --dry-run
```

**Proceed only after confirming the target, backups and approval.** Skip deletion if the cluster is already gone.

```bash
omnictl cluster delete talos-prod-cluster-v2 --destroy-disconnected-machines
omnictl get machines
```

Wait for the old managed machines to disappear from Omni and their VMs to disappear from Proxmox.

### 2. Apply the machine classes and provision Talos

Omni stores its own copies of the machine classes and template. Apply all four classes before syncing the template.
Template sync manages the MachineSets. An outdated copy can select the wrong disks or start an unintended Talos upgrade.
Omni applies CPU, memory, disk and machine identity changes only when it provisions a replacement VM.

```bash
omnictl apply -f omni/machine-classes/hp-sff-control-plane.yaml
omnictl apply -f omni/machine-classes/hp-sff-worker.yaml
omnictl apply -f omni/machine-classes/threadripper-gpu-worker.yaml
omnictl apply -f omni/machine-classes/hp-micro-worker.yaml
omnictl get machineclasses

omnictl cluster template validate \
  -f omni/cluster-template/cluster-template-prod-v2.yaml
omnictl cluster template sync \
  -f omni/cluster-template/cluster-template-prod-v2.yaml \
  --dry-run
```

Compare the preview with the intended machines, disks and versions. Stop on any unexpected replacement.
After approval, sync the template and watch the four Proxmox requests.

```bash
omnictl cluster template sync \
  -f omni/cluster-template/cluster-template-prod-v2.yaml

omnictl get machinerequeststatuses -w
```

Stop the watch with `Ctrl-C` when all four requests show `Provision Complete`.
The four [bare-metal workers](https://mitchross.github.io/talos-argocd-proxmox/domains/hosts/bare-metal-talos/) and the TrueNAS VM make no Proxmox requests.
Check that all five appear in Omni after PXE boot.

```bash
omnictl get machines
```

If you plan to reuse disks, check them after you configure `talosctl` in step 3.
**Do not wait for cluster readiness here.** The nodes need Cilium from step 5.

### 3. Authenticate and get cluster access

Sign in again if you changed shells. Use the same endpoint and service account as in [the connection check](#connect-to-omni).
Check the cluster name against the template. Back up existing client configuration before replacing it.
The `--force` option can overwrite a matching kubeconfig entry.

```bash
eval "$(op signin)"
export OMNI_ENDPOINT=https://omni.vanillax.me:443
OMNI_SERVICE_ACCOUNT_KEY="$(op read 'op://homelab-prod/talos-prod-sa/OMNI_SERVICE_ACCOUNT_KEY')"
export OMNI_SERVICE_ACCOUNT_KEY

omnictl kubeconfig \
  --cluster talos-prod-cluster-v2 \
  --service-account \
  --user talos-prod-sa \
  --force

talosctl config contexts
```

A stale local context can make `omnictl talosconfig` create a duplicate with a numeric suffix.
The next command removes that local entry without prompting. Run it only if the listed context belongs to the old cluster.

```bash
talosctl config remove omni-prod-talos-prod-cluster-v2 -y
```

Load the Talos configuration and check the Kubernetes target. The service account kubeconfig uses a bearer token.

```bash
omnictl talosconfig --cluster talos-prod-cluster-v2
kubectl config current-context
kubectl get nodes -o wide
```

Confirm the expected cluster and nodes before any write. Nodes can remain `NotReady` until Cilium provides pod networking.
Wait for full cluster readiness in step 8.

Reused data disks can contain old partitions that prevent Longhorn from using them.
Verify the disk serials and backups. Get approval before [wiping a reused data disk](https://mitchross.github.io/talos-argocd-proxmox/domains/hosts/bare-metal-talos/#5-wipe-reused-data-disks).

### 4. Install Gateway API CRDs

This lab uses the standard Gateway API v1.6.1 definitions.
Check [Cilium compatibility](https://docs.cilium.io/en/stable/network/servicemesh/gateway-api/gateway-api/) before changing either version.
Install the full standard bundle before Cilium. The upgrade policy rejects mixing the standard and experimental bundles. This lab needs no experimental routes.

```bash
kubectl apply --server-side -f https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.6.1/standard-install.yaml
kubectl get crd gateways.gateway.networking.k8s.io httproutes.gateway.networking.k8s.io
```

Both definitions must exist before Cilium starts.

### 5. Install Cilium (CNI)

The template leaves pod networking to Cilium. Argo CD needs that network before it can start.

[![Until Cilium supplies the pod network, nodes can stay NotReady. When all nodes are Ready, test pod traffic between nodes.][cilium-network]][cilium-network]

Install Cilium once. The command reads the [chart version](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/networking/cilium/kustomization.yaml) from Git, just like the bootstrap script.
Match the cluster name and Envoy mode in [the managed settings](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/networking/cilium/values.yaml).
Leave Hubble off during bootstrap so Argo CD manages its certificates in wave 0.

```bash
if command -v cilium >/dev/null 2>&1; then
  CILIUM_CMD=cilium
else
  CILIUM_CMD=cilium-cli
fi

CILIUM_VERSION=$(awk '$1 == "version:" {print $2}' infrastructure/networking/cilium/kustomization.yaml)
"$CILIUM_CMD" install \
    --version "${CILIUM_VERSION:?Missing Cilium chart version}" \
    --set cluster.name=talos-prod-cluster-v2 \
    --set routingMode=tunnel \
    --set tunnelProtocol=vxlan \
    --set ipam.mode=kubernetes \
    --set kubeProxyReplacement=true \
    --set securityContext.capabilities.ciliumAgent="{CHOWN,KILL,NET_ADMIN,NET_RAW,IPC_LOCK,SYS_ADMIN,SYS_RESOURCE,DAC_OVERRIDE,FOWNER,SETGID,SETUID}" \
    --set securityContext.capabilities.cleanCiliumState="{NET_ADMIN,SYS_ADMIN,SYS_RESOURCE}" \
    --set cgroup.autoMount.enabled=false \
    --set cgroup.hostRoot=/sys/fs/cgroup \
    --set k8sServiceHost=localhost \
    --set k8sServicePort=7445 \
    --set hubble.enabled=false \
    --set hubble.relay.enabled=false \
    --set hubble.ui.enabled=false \
    --set gatewayAPI.enabled=true \
    --set gatewayAPI.enableAlpn=true \
    --set gatewayAPI.enableAppProtocol=true \
    --set envoy.xdsMode=split
"$CILIUM_CMD" status --wait --wait-duration 5m
kubectl get nodes
```

Wait for all nine nodes to reach `Ready`. Check these settings before Argo CD takes over in wave 0.

| Setting | Why it matters |
| --- | --- |
| Chart version | A different version triggers an upgrade during bootstrap. Check the version in the reviewed checkout. |
| `routingMode=tunnel` and `tunnelProtocol=vxlan` | A change in routing mode restarts the agents. The shed's Wi-Fi bridge needs encapsulated pod traffic. |
| `envoy.xdsMode=split` | Switching modes during bootstrap can leave Envoy without listeners. Gateway addresses then refuse connections. |
| `cluster.name=talos-prod-cluster-v2` | Hubble certificates must match the cluster name. A mismatch can cause TLS errors. |
| Hubble, relay and UI disabled | Argo CD enables Hubble in wave 0 and manages its TLS certificates. Mixing certificates can block later waves. |

Then [check connectivity between pods](https://mitchross.github.io/talos-argocd-proxmox/disaster-recovery/#check-cross-node-pod-networking-before-you-bootstrap).

```bash
kubectl -n kube-system exec ds/cilium -c cilium-agent -- cilium-health status
```

Stop if any node lacks `1/1` for either `Node` or `Endpoints`. A ready node can still have a broken pod network.

### 6. Pre-seed 1Password secrets

1Password Connect and External Secrets need three initial Secrets to read the other credentials from the vault.
Confirm the target again with `kubectl config current-context`.
Use a private shell with tracing off. Run this block as a unit so a failed vault read stops the setup.

```bash
(
  set -euo pipefail
  credentials=$(op read 'op://homelab-prod/1passwordconnect/1password-credentials.json')
  token=$(op read 'op://homelab-prod/1password-operator-token/credential')
  test -n "$credentials"
  test -n "$token"

  for ns in 1passwordconnect external-secrets; do
    kubectl create namespace "$ns" --dry-run=client -o yaml | kubectl apply -f -
  done

  printf '%s' "$credentials" | kubectl -n 1passwordconnect create secret generic 1password-credentials \
    --from-file=1password-credentials.json=/dev/stdin --dry-run=client -o yaml | kubectl apply -f -
  printf '%s' "$token" | kubectl -n 1passwordconnect create secret generic 1password-operator-token \
    --from-file=token=/dev/stdin --dry-run=client -o yaml | kubectl apply -f -
  printf '%s' "$token" | kubectl -n external-secrets create secret generic 1passwordconnect \
    --from-file=token=/dev/stdin --dry-run=client -o yaml | kubectl apply -f -
)
```

Expect two namespaces and three Secrets. The dry runs generate YAML for `kubectl apply`, which writes to the cluster.
Stop on any error. Check the vault paths and permissions without printing secret contents.

```bash
kubectl -n 1passwordconnect get secret 1password-credentials 1password-operator-token -o name
kubectl -n external-secrets get secret 1passwordconnect -o name
```

Confirm all three names before continuing.

<a name="7-bootstrap-argocd"></a>

### 7. Bootstrap Argo CD

```bash
./scripts/bootstrap-argocd.sh
kubectl -n argocd get application root
```

The [script](https://github.com/mitchross/talos-argocd-proxmox/blob/main/scripts/bootstrap-argocd.sh) checks Cilium, installs Argo CD, seeds `argocd-redis` and applies [`root.yaml`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/controllers/argocd/root.yaml).
Argo CD then manages its own installation and syncs the apps from Git. Confirm that `root` exists. If the script reports a version mismatch, compare the installed Cilium image with the chart in step 5.

<a name="8-verify"></a>

### 8. Verify the cluster and restored data

Wait for Omni and check the nine nodes. The full readiness check belongs here, after Cilium starts.

```bash
omnictl cluster template status \
  -f omni/cluster-template/cluster-template-prod-v2.yaml \
  --wait 30m

kubectl get nodes -o wide
kubectl -n longhorn-system get nodes.longhorn.io
kubectl get applications -n argocd -w
```

Compare the disks with the [disk map](https://mitchross.github.io/talos-argocd-proxmox/domains/storage/disk-map/).
Watch for `Synced` and `Healthy`. Stop the watch with `Ctrl-C`.
Check the [sync waves](https://mitchross.github.io/talos-argocd-proxmox/domains/argocd/argocd/#current-wave-ordering) and restore results.

```bash
kubectl get applications -n argocd \
  -o custom-columns='NAME:.metadata.name,WAVE:.metadata.annotations.argocd\.argoproj\.io/sync-wave,SYNC:.status.sync.status,HEALTH:.status.health.status'

kubectl get pvc -A
kubectl get restores.kopiur.home-operations.com -A \
  -o custom-columns='NAMESPACE:.metadata.namespace,NAME:.metadata.name,PHASE:.status.phase,RESULT:.status.resolved.resolution,BACKUP:.status.resolved.kopiaSnapshotID'
```

Wave 6 creates the workload ApplicationSet. Its generated apps sync independently.
Each app's Postgres Deployment uses the same recovery path as other protected volumes. No separate database restore script is required.

A persistent volume claim (PVC) can stay `Pending` while kopiur copies data. A `Bound` claim can still be empty.
Check the restored backup ID against the preflight record. **Stop if you expected data and see `NoSnapshot`**, even with `Completed`.

Check the first backup after recovery for every database. Check Temporal first, then compare the backups for all namespaces.

```bash
kubectl -n temporal get snapshots.kopiur.home-operations.com --sort-by=.metadata.creationTimestamp
kubectl get snapshots.kopiur.home-operations.com -A --sort-by=.metadata.creationTimestamp \
  -o custom-columns='NAMESPACE:.metadata.namespace,NAME:.metadata.name,SOURCE:.status.snapshot.identity.sourcePath,'\
'START:.status.timing.startTime,PHASE:.status.phase,NEW:.status.stats.filesNew,'\
'CHANGED:.status.stats.filesModified,UNCHANGED:.status.stats.filesUnchanged,'\
'FAILED:.status.stats.filesFailed,ID:.status.snapshot.kopiaSnapshotID'
```

For each database, find a `Succeeded` snapshot that started after the rebuild. Confirm its backup ID and check for failed files.
At least one of `NEW`, `CHANGED` or `UNCHANGED` must show files. An incremental backup can have zero new files.
[Check the restore canary and read known records](https://mitchross.github.io/talos-argocd-proxmox/disaster-recovery/#post-restore-acceptance) before reopening the apps.

To inspect Argo CD locally, start a port forward. Open `https://localhost:8080` and use the configured password from 1Password.
Stop the tunnel with `Ctrl-C`.

```bash
kubectl port-forward svc/argocd-server -n argocd 8080:443
```

<a name="cluster-access-omni-service-account"></a>

### Omni service account

For initial setup, sign in as an authorized administrator and check `omnictl serviceaccount list`.
Create the lab's administrator account only if it is missing and you have approval.
Use the CLI. Keys from the UI can cause [EdDSA verification errors](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/docs/TROUBLESHOOTING.md).

```bash
omnictl serviceaccount create talos-prod-sa --role=Admin
```

Save the endpoint and private key immediately in the `talos-prod-sa` item in 1Password.
For renewal, use `omnictl serviceaccount renew talos-prod-sa` from an authorized session.
Store the new key, repeat [the connection check](#connect-to-omni) and refresh the [client configuration](#3-authenticate-and-get-cluster-access).
Verify access before retiring the old key. Close the shell when finished.

If `talosctl` opens a browser for the service account, do not select **Grant Access**.
Check the 1Password sign-in and both exported variables first.
Check access to the control plane with its current internal address.

```bash
CONTROL_PLANE_IP=$(kubectl get nodes -l node-role.kubernetes.io/control-plane \
  -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
talosctl -n "${CONTROL_PLANE_IP:?No control plane IP}" version --short
```

### If a step fails

Stop at the failed check. Inspect [networking](https://mitchross.github.io/talos-argocd-proxmox/domains/networking/topology/), [sync status](https://mitchross.github.io/talos-argocd-proxmox/domains/argocd/argocd/) or [restore conditions](https://mitchross.github.io/talos-argocd-proxmox/disaster-recovery/#signs-of-a-real-problem).
Keep the replica rebuild limit at two per node during mass recovery.

**Keep the only control plane intact.** Deleting it removes the only etcd member.
Revert configuration errors through a pull request. Reverting Git cannot recover deleted data.
Keep the affected writers stopped until you [verify the recovered data](https://mitchross.github.io/talos-argocd-proxmox/disaster-recovery/#post-restore-acceptance).
<!-- --8<-- [end:bootstrap] -->

[bootstrap-map]: docs/assets/cluster-bootstrap.svg
[cilium-network]: docs/assets/cilium-bootstrap.svg

## Contributing

Read the [project conventions](CLAUDE.md). Open a pull request from a feature branch.

## License

MIT License
