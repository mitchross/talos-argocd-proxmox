# ComfyUI on Talos + ArgoCD

GPU-backed image and video generation service. It uses the
[`yanwk/comfyui-boot`](https://github.com/YanWenKun/ComfyUI-Docker) MEGAPAK
image: ComfyUI, about 65 custom nodes, and Nunchaku, SageAttention and
FlashAttention built for the image's PyTorch. ComfyUI publishes no official
container image. It runs on the GPU worker behind Gateway API.

## How it's wired

```
users → https://comfyui.vanillax.me
     → gateway-internal-technitium → HTTPRoute: comfyui-route
     → Service (comfyui-service:8188)
     → Deployment: comfyui  (GPU pod, at most one replica, Recreate)
            │
            ├── /root/ComfyUI                ← from the image on every start
            ├── /root/ComfyUI/custom_nodes   ← image nodes + the extras from pre-start.sh
            │
            │   PVC: comfyui-storage-smb (SMB RWM, 250Gi, TrueNAS), by subPath
            ├── /root/ComfyUI/models         ← models/     shared model repo
            ├── /root/ComfyUI/user           ← user/       workflows, settings, Manager data
            ├── /root/ComfyUI/input          ← input/
            ├── /root/ComfyUI/output         ← output/
            ├── /root/.cache/huggingface/hub ← hf-hub/
            ├── /root/.cache/torch/hub       ← torch-hub/
            │
            ├── /root/ComfyUI/user/__manager/config.ini ← ConfigMap
            ├── /root/user-scripts/pre-start.sh         ← ConfigMap, copied to an emptyDir
            └── /opt/custom-nodes (read-only)           ← ConfigMap
```

- Namespace: `comfyui`
- GPU: one full RTX 3090 (Ampere, compute 8.6) via `nvidia.com/gpu: 1`.
- Priority: `gpu-workload-preemptible`. Muse holds the only RTX 3090, so ComfyUI stays at zero replicas.
  Use the [GPU scale-swap runbook](../../../docs/domains/ai-gpu/gpu-scale-swap.md) to start it.
- Strategy: `Recreate`. This is mandatory. RWM SMB allows multi-attach in theory, but the app isn't safe to multi-write.

## What the image owns and what persists

| Part | Comes from | Change it by |
|------|------------|--------------|
| ComfyUI, its frontend, the Manager, Python packages, bundled nodes | The image, copied into the container on every start | Merging the Renovate image bump |
| Extra nodes | `scripts/pre-start.sh` clones them on every start | Editing the list in Git |
| Models, workflows, settings, inputs, outputs, model caches | The SMB share | Using ComfyUI |

- An image bump updates the whole app. Nothing on the share can hold an old ComfyUI back.
- A node installed in the Manager UI lasts until the pod restarts. Add it to `scripts/pre-start.sh` to keep it.
- Extra nodes follow their default branch, so a restart can bring a newer node version.
- If a clone fails, the script logs `[WARN]` and ComfyUI starts without that node.

## Storage model

> [!WARNING]
> **Most of the data is still in the archive (2026-12-11).**
> The share holds only `models/`, with a few files added since the archive.
> The old share is at `/mnt/BigTank/General/AI Models/comfyui-archive-2026-12-11/` on TrueNAS.
> Before you scale ComfyUI up or open ComfyUI Desktop, copy back what you need:
>
> ```bash
> A="/mnt/BigTank/General/AI Models/comfyui-archive-2026-12-11"
> rsync -a "$A/models/"         /mnt/ai-pool/comfyui/models/   # 504G
> rsync -a "$A/ComfyUI/user/"   /mnt/ai-pool/comfyui/user/     # workflows and settings
> rsync -a "$A/ComfyUI/input/"  /mnt/ai-pool/comfyui/input/
> rsync -a "$A/ComfyUI/output/" /mnt/ai-pool/comfyui/output/
> ```
>
> Leave the archived `ComfyUI/` code, `custom_nodes/`, `.local/` and `.cache/` where they are. The image provides those.
> The archived `user/` folder is from ComfyUI 0.19. Nobody has started this image with it yet.

The PVC is a **static, pre-provisioned SMB PV** pointing at
`//192.168.10.133/comfyui` on TrueNAS (see `pvc.yaml`). It authenticates with
the `smbcreds` secret. SMB replaces NFS so a password protects access instead of an IP allowlist. It is **not** a dynamically provisioned Longhorn
volume. This has four consequences:

- **The 250Gi PVC is a quota and handle.** The real data lives on TrueNAS.
  Deleting and recreating the PVC, or the whole namespace, does **not** delete
  the models. The backing SMB share persists across cluster rebuilds.
- **Models live in the shared repo** at `<share>/models/` (standard ComfyUI
  per-type folders). ComfyUI Desktop on the CachyOS box shares it, mounted
  there at `/mnt/nas/comfyui/models`. The app and its auto-downloader read
  and write the shared repo directly.
- **`download/job.yaml` fills gaps.** The separate one-shot Job
  (`comfyui-download-models`) uses `huggingface_hub` and `HF_TOKEN` to pull
  specific model files to the same shared repo. It is idempotent. The Python
  script checks `os.path.exists(dest)` before downloading. Re-running the
  Job is safe, and it only fetches what's missing.
- **The share holds no app code.** Kubernetes creates a missing share folder
  on first mount. On each start the entrypoint adds the image's small default
  files, such as the preview decoders in `models/vae_approx/`, and never
  overwrites a file.

**To reset the models, don't delete the PVC.** SSH into
TrueNAS and clean up `/mnt/ai-pool/comfyui/models/` selectively.
The models repo is shared with ComfyUI Desktop, so deleting there
deletes for both.

## Files

| File | Purpose |
|------|---------|
| `namespace.yaml` | `comfyui` namespace |
| `pvc.yaml` | Static SMB PV + PVC (250Gi RWM, `smb.csi.k8s.io` driver, `smbcreds` auth) |
| `app/deployment.yaml` | GPU Deployment, init-container to seed `pre-start.sh`, main container |
| `app/service.yaml` | ClusterIP with named port `http:8188` (required for HTTPRoute) |
| `httproute.yaml` | External HTTPRoute for `comfyui.vanillax.me` |
| `externalsecret.yaml` | Pulls `HF_TOKEN` from 1Password for the Job and the deployment |
| `app/config.ini`, `scripts/pre-start.sh`, `image_to_llamacpp_base64.py` | ConfigMap sources, generated in `kustomization.yaml` |
| `workflows/` | Sample ComfyUI workflows (not auto-loaded, drop into the UI) |
| `download/job.yaml` | One-shot HuggingFace downloader (idempotent) |
| `kustomization.yaml` | Ties the files together |

## Container image

```
yanwk/comfyui-boot:cu134-megapak-pt216-<build date>@sha256:<digest>
```

- CUDA 13.4, PyTorch 2.16 and Python 3.13. Each build carries the ComfyUI release of its date.
- Nunchaku, SageAttention, FlashAttention and xFormers come built for this PyTorch. Do not install wheels for them.
- The image includes the CUDA devkit, so a node can compile PyTorch C++ extensions when it installs.
- Renovate follows the build date inside the `cu134-megapak-pt216` line and pins the digest.
  To move to a new CUDA or PyTorch line, edit the tag and the Renovate rule by hand.
- CUDA 13 needs NVIDIA driver 580 or newer on the node.

### Env the deployment sets

| Var                   | Value                                                  | Why |
|-----------------------|--------------------------------------------------------|-----|
| `CLI_ARGS`            | `--enable-manager --enable-manager-legacy-ui`          | The entrypoint passes only `--listen --port 8188`. Without these flags the Manager is off. |
| `TORCH_CUDA_ARCH_LIST`| `8.6`                                                  | RTX 3090 (Ampere). Makes custom-node C++ builds target the right architecture. |
| `CMAKE_ARGS`          | `-DBUILD_opencv_world=ON -DWITH_CUDA=ON -DCUDA_FAST_MATH=ON -DWITH_CUBLAS=ON` | Fast CUDA math for OpenCV-using nodes. |
| `HF_TOKEN`            | from `comfyui-secrets`                                 | HuggingFace gated-model access + the downloader Job. |

### Resources

```
requests: cpu 2,  memory 8Gi,  nvidia.com/gpu 1
limits:           memory 80Gi, nvidia.com/gpu 1
```

The RAM limit is high because big diffusion models hold the VAE and UNet
partially in CPU memory during swap. Don't shrink the limit without
watching for OOM on large-batch runs.

## Deployment

ArgoCD applies this automatically (directory = Application).
For a manual apply in dev or an emergency:

```bash
kubectl apply -k my-apps/ai/comfyui/
```

`infrastructure/gpu/nvidia-gpu-operator/` manages the GPU-node prerequisites
(extensions, device plugin, runtime class). Don't
re-apply them from here.

## Interactions with other apps

- **Muse** (`llamacpp-server` in the `vllm` namespace) holds the only RTX 3090. ComfyUI stays at zero replicas until a
  deliberate GPU scale-swap. Its caption and text bridge calls Muse through the in-cluster Bifrost gateway.
  The bridge rewrites saved llama.cpp, LiteLLM and vLLM URLs to Bifrost and refuses any other endpoint.
- **Open WebUI** uses ComfyUI for image generation:
  `COMFYUI_BASE_URL=http://comfyui-service.comfyui.svc.cluster.local:8188`.
  See `my-apps/ai/open-webui/open-webui-configmap.env`.

## Gotchas

- **Don't delete the PVC to "clean up".** The SMB share is shared state.
  Deleting the PVC drops the K8s handle but leaves the data on TrueNAS.
  Recreating the PVC remounts the same data.
- **Manager `config.ini` via `subPath`.** The mount uses `subPath:
  config.ini` because a full directory mount would hide the rest of the
  manager dir.
- **`pre-start.sh` needs a writable copy.** The entrypoint runs `chmod` on it, and a ConfigMap
  mount is read-only. An init container copies it to an emptyDir.
- **`download-models-job` is a Job with ArgoCD hooks** (`hook: Sync`,
  `hook-delete-policy: BeforeHookCreation`). Without them, a Renovate image
  bump on the Python base would wedge ArgoCD on "Job is immutable".
- **SMB `rsize`/`wsize` 4MiB and `max_credits=64`** set
  model-read throughput on the 10GbE TrueNAS link. Don't drop them unless
  you're debugging CIFS quirks.
