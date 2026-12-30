# Bootstrap the Talos cluster

Use the [README procedure](https://github.com/mitchross/talos-argocd-proxmox#rebuild-and-bootstrap) to rebuild this lab.
For a first installation on your own hardware, start with the [Omni starter](https://github.com/mitchross/sidero-omni-talos-proxmox-starter#quick-start).

## Rebuild and bootstrap

--8<-- "README.md:bootstrap"

[bootstrap-map]: assets/cluster-bootstrap.svg
[cilium-network]: assets/cilium-bootstrap.svg

## Upgrades and troubleshooting

- A merge changes the desired machine versions in Git. Omni performs the upgrade separately.
  Check supported pairs in `omnictl get talosversions`. Upgrade Talos first, check extensions, then upgrade Kubernetes.
- Use `KubeletConfig` in the template. Combining it with `.machine.kubelet` can block an upgrade.
  Check the [CI schema](https://github.com/mitchross/talos-argocd-proxmox/blob/main/.github/workflows/cluster-ci.yml) and [kopiur rendering target](https://github.com/mitchross/talos-argocd-proxmox/blob/main/infrastructure/backup/kopiur-operator/kustomization.yaml) separately.
- Back up Omni before [updating the server and CLI](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/omni/README.md#updating-omni).
  Confirm that the console loads and the existing clusters remain healthy.
- Check [GPU disk sizing](https://github.com/mitchross/talos-argocd-proxmox/blob/main/omni/docs/threadripper-gpu-cluster.md#sizing) before replacing a VM.
  Check healthy replicas before taking a worker offline. Older volumes can have a single replica.
