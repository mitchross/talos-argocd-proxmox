# Bootstrap the Talos cluster

Use this runbook to provision this lab and give Argo CD control of the apps.
For a first lab, start with the [Omni starter](https://github.com/mitchross/sidero-omni-talos-proxmox-starter).
The commands below target this repository's machines, network and vault.

> **A planned rebuild deletes Kubernetes objects and Longhorn volumes.**
> Get approval for the outage and data loss window. Complete the [recovery checklist](https://mitchross.github.io/talos-argocd-proxmox/disaster-recovery/#pre-nuke-checklist).
> If a backup is missing or unverified, stop.

## Prerequisites

- Keep Omni, DNS, the Proxmox providers, TrueNAS and the RustFS backup repository online.
  Check the [Omni setup](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/omni/README.md) and [provider configuration](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/proxmox-providers/docker-compose.yml).
- Use a reviewed checkout. Recover the private `omni/cluster-template/patches/docker-hub-auth.yaml` from secure storage. Keep it out of Git.
- Run each step from the repository root in Bash. Install `omnictl`, `talosctl`, `kubectl`, `kustomize`, Helm, the Cilium CLI and the 1Password CLI.
- Match `omnictl` to the [Omni server release](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/omni/omni.env.example).
  Check [Talos and Kubernetes](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/cluster-template/cluster-template-prod-v2.yaml), [Cilium](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/networking/cilium/kustomization.yaml) and [Argo CD](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/controllers/argocd/kustomization.yaml) in Git.

### Connect to Omni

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
With a service account key, `omnictl` uses `OMNI_ENDPOINT` instead of the endpoint in your local context.

## 1. Remove the old cluster

Skip this step for a first installation or if the old cluster is already gone.

> **This deletes the cluster and removes disconnected machines from Omni.**
> Check the target against the approved rebuild plan. Confirm that you can restore the data before continuing.

Replace `<confirmed-cluster>` with the approved name. Run the commands separately.

```bash
omnictl cluster delete '<confirmed-cluster>' --destroy-disconnected-machines
omnictl get machines
```

Wait for the old managed machines to disappear from Omni and their VMs to disappear from Proxmox.

## 2. Provision Talos

Omni stores its own copies of the machine classes and template. Apply the classes before syncing the template.
Changing a class affects replacement VMs. It leaves existing VM disks and memory unchanged.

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
The four [bare-metal workers](domains/hosts/bare-metal-talos.md) and the TrueNAS VM boot over the network through the Pi.
They appear in `omnictl get machines`. Check disk identity before reusing any storage.

## 3. Authenticate and get cluster access

[Connect to Omni](#connect-to-omni) again if you changed shells.
Check the cluster name against the template. Back up existing client configuration before replacing it.
The `--force` option can overwrite a matching kubeconfig entry.

```bash
omnictl kubeconfig \
  --cluster talos-prod-cluster-v2 \
  --service-account \
  --user talos-prod-sa \
  --force

talosctl config contexts
```

If the local Talos context belongs to the previous installation, remove only that stale entry.
Skip the next command if the entry is absent or still in use.

```bash
talosctl config remove omni-prod-talos-prod-cluster-v2
```

Load the Talos configuration and check the Kubernetes target.

```bash
omnictl talosconfig --cluster talos-prod-cluster-v2
kubectl config current-context
kubectl get nodes -o wide
```

Confirm the expected cluster and nodes before any write. Nodes can remain `NotReady` until Cilium provides pod networking.
Wait for full cluster readiness in step 8.

## 4. Install Gateway API definitions

This lab uses the standard Gateway API v1.6.1 definitions.
Check [Cilium compatibility](https://docs.cilium.io/en/stable/network/servicemesh/gateway-api/gateway-api/) before changing either version.
Keep the standard and experimental channels separate.

```bash
kubectl apply --server-side -f https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.6.1/standard-install.yaml
kubectl get crd gateways.gateway.networking.k8s.io httproutes.gateway.networking.k8s.io
```

Both definitions must exist before Cilium starts.

## 5. Install Cilium

Argo CD needs working pod networking to start. Install Cilium once using the chart version from Git.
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

Expect all nodes to reach `Ready`. Then [check connectivity between pods](disaster-recovery.md#check-cross-node-pod-networking-before-you-bootstrap).

```bash
kubectl -n kube-system exec ds/cilium -c cilium-agent -- cilium-health status
```

Stop if any node lacks `1/1` for either `Node` or `Endpoints`. A ready node can still have a broken pod network.

## 6. Connect the secrets controllers

1Password Connect and External Secrets need three initial Secrets.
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

Expect two namespaces and three Secrets. Stop on any error. Check the vault paths and permissions without printing secret contents.

## 7. Bootstrap Argo CD

```bash
./scripts/bootstrap-argocd.sh
kubectl -n argocd get application root
```

The [script](https://github.com/mitchross/talos-argocd-proxmox/blob/main/scripts/bootstrap-argocd.sh) checks Cilium, installs Argo CD, prepares Redis authentication and applies the root Application.
Confirm that `root` exists. If the script reports a version mismatch, compare the installed Cilium image with the chart in step 5.

## 8. Verify recovery

```bash
omnictl cluster template status -f omni/cluster-template/cluster-template-prod-v2.yaml --wait 30m
kubectl get nodes -o wide
kubectl -n argocd get applications
kubectl -n longhorn-system get nodes.longhorn.io
kubectl get pvc,restore -A
```

1. Check node readiness and versions against the template. Compare storage placement with the [disk map](domains/storage/disk-map.md).
2. Check sync and health for each app. [Root waves](https://mitchross.github.io/talos-argocd-proxmox/domains/argocd/argocd/#current-wave-ordering) order direct children. Generated apps sync independently.
3. Check the backup ID for each restored volume. A claim can stay `Pending` during a restore. A `Bound` claim can still be empty.
4. [Read known records and verify the next backups](disaster-recovery.md#post-restore-acceptance) before reopening the apps.

To inspect the Argo CD interface, run the following command. Open `https://localhost:8080` on the same machine.
Stop the tunnel with `Ctrl-C`.

```bash
kubectl -n argocd port-forward svc/argocd-server 8080:443
```

## Omni service account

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
Use `talosctl -n <node-ip> version --short` to check access to one node.

## Upgrades and troubleshooting

- A merge changes the desired machine versions in Git. Omni performs the upgrade separately.
  Check supported pairs in `omnictl get talosversions`. Upgrade Talos first, check extensions, then upgrade Kubernetes.
- Use `KubeletConfig` in the template. Combining it with `.machine.kubelet` can block an upgrade.
  Check the [CI schema](https://github.com/mitchross/talos-argocd-proxmox/blob/main/.github/workflows/cluster-ci.yml) and [kopiur rendering target](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/backup/kopiur-operator/kustomization.yaml) separately.
- Back up Omni before [updating the server and CLI](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/omni/README.md#updating-omni).
  Confirm that the console loads and the existing clusters remain healthy.
- Check [GPU disk sizing](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/docs/threadripper-gpu-cluster.md#sizing) before replacing a VM.
  Check healthy replicas before taking a worker offline. Older volumes can have a single replica.

## If a step fails

Stop at the failed check. Inspect [networking](domains/networking/topology.md), [sync status](domains/argocd/argocd.md) or [restore conditions](disaster-recovery.md#signs-of-a-real-problem).
Keep the replica rebuild limit at two per node during mass recovery.

**Keep the only control plane intact.** Deleting it removes the only etcd member.
Revert configuration errors through a pull request. Reverting Git cannot recover deleted data.
Keep the affected writers stopped until you [verify the recovered data](disaster-recovery.md#post-restore-acceptance).
