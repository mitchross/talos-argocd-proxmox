# GPU scale-swap runbook

Use this procedure to switch the cluster RTX 3090 between Muse and ComfyUI.
Change both replica counts in Git. The AMD server and the desktop RTX 3090 operate independently.

To switch the NVIDIA card,
set the current owner to 0 replicas and the new owner to 1 replica in one
commit.

[Find the owner](#who-holds-the-cards) · [Check prerequisites](#before-you-start) · [Roll back](#roll-back) · [Trace GPU requests](index.md)

## The rule

The NVIDIA workloads below request whole `nvidia.com/gpu` cards. Time-slicing is off.
Each Deployment uses
`strategy: Recreate`. **Never run two pods on one card.**

Two mechanisms enforce the rule:

1. The scheduler holds a scaled-up pod in `Pending` until the outgoing pod
   releases its card. `Insufficient nvidia.com/gpu` during a swap is normal.
2. Argo CD selfHeal reverts `kubectl scale`. Only the value committed in Git
   moves a card.

## Who holds the cards

| App | Cards | `replicas` in Git | File |
|---|---:|---:|---|
| `llamacpp-server` (Muse; the Qwen4 and Muse Unbound models need 2) | 1 | `1` | `my-apps/ai/vllm/kustomization.yaml` |
| Strata (Qwen3.8-Flash-Next, parked) | 2 | `0` | `my-apps/ai/strata/kustomization.yaml` |
| ComfyUI | 1 | `0` | `my-apps/ai/comfyui/app/deployment.yaml` |

The GPU node has one RTX 3090, so one app runs at a time. An app that needs two
cards stays `Pending`: Strata, Qwen4 and Muse Unbound cannot run on this hardware.
The node also has an RX 6800 (16 GB). NVIDIA workloads cannot use it; `amd-gpu-plugin`
offers it as `amd.com/gpu: 1`, and `my-apps/ai/llamacpp-amd` runs on it with Vulkan.

A `replicas` entry in an app's `kustomization.yaml` overrides the value in its
`deployment.yaml`. vLLM and Strata have that entry, so edit the kustomization
for those two.

## Before you start

- Pick the target state from the table above. Confirm the total is one card.
- Read [What stops while Muse is offline](#what-stops-while-vllm-is-at-0). Requests for Muse fail while its server is offline.
- If the incoming app is a different LLM backend, plan the Service and HTTPRoute change for the same commit. Both LAN hostnames, `vllm.vanillax.me` and `llama.vanillax.me`, route to the same Service, `vllm-service`.

## Swap the cards

Check the current owner before editing Git. Expect one active NVIDIA workload. Stop if ownership differs from the table.

```bash
kubectl -n vllm get deploy
kubectl -n comfyui get deploy
kubectl -n strata get deploy
```

```mermaid
flowchart TB
    accTitle: How does the RTX 3090 change owners?
    accDescr: Commit both replica counts. After merge, the incoming pod waits for the old pod to release the card.
    E[Edit both replica counts<br/>in one commit] --> P[PR and merge] --> A[Argo CD syncs]
    A --> O[Old pod stops,<br/>card freed] --> N[New pod: Pending, then Running]
```

1. Edit the outgoing and incoming replica counts in one commit.
2. Open a PR. The operator decides when to merge.
3. After the merge, wait for the outgoing pod to release the card. The incoming
   pod stays `Pending` until then. Do not change anything to clear `Pending`.
4. Verify the result:

    ```bash
    kubectl -n vllm get pods
    kubectl -n comfyui get pods
    kubectl -n gpu-operator exec ds/nvidia-powerlimit -- nvidia-smi
    ```

    Expect the incoming pod to be ready and the card's power limit to be 200 W.
    For Muse, check `curl -fsS https://vllm.vanillax.me/v1/models` for the model name.
    For ComfyUI, run a small image job. Check events if the old pod has stopped and the replacement stays pending.

## Roll back

Revert the swap commit through a PR. Argo CD applies the earlier replica counts,
and the same wait-then-verify steps apply.

## What stops while Muse is offline { #what-stops-while-vllm-is-at-0 }

Any request for cluster Muse loses its backend. This includes Hermes helper tasks and Hindsight reflection.
Nemotron on the RX 6800 remains a separate choice. Bifrost does not switch models automatically.

ComfyUI's vision-to-image helper calls the chat backend. Both apps need the one
RTX 3090, so the helper has no backend while ComfyUI holds the card.

## Rules

- Do not run `kubectl scale`. Argo CD selfHeal reverts it.
- Do not set `NVIDIA_VISIBLE_DEVICES` or `CUDA_VISIBLE_DEVICES` in workload
  pods. The device plugin assigns cards. The `nvidia-powerlimit` DaemonSet is
  the one intended exception.
- Do not switch a GPU Deployment to `RollingUpdate`. `Recreate` releases the
  whole card first and avoids a Multi-Attach error on the app's disk.
- Do not raise the power cap for more throughput. `POWER_LIMIT_WATTS` is set to
  `200` in `infrastructure/gpu/nvidia-gpu-operator/powerlimit-daemonset.yaml`.
  The house electrical circuit sets that limit.

Related pages: [model catalog](model-catalog.md),
[Context and speed on RTX 3090s](3090-llm-optimization.md).
