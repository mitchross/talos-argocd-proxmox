# AI / GPU Workload Guidelines

## LLM Backend

The active backend is **llama.cpp** (`llama-server`) in the `vllm` namespace, as a trial. vLLM is the rollback. Never use Ollama. See
[`vllm/README.md`](vllm/README.md) for the pinned checkpoint, staging order,
runtime flags, reasoning/sampling controls and rollback.

- Active model ID: `muse-glimmer-1.5-30b-uncensored` served by `models/muse-int4-dflash-llamacpp` (`llama-server` CUDA `b13810`, one RTX 3090, `--ctx-size 262144 --parallel 3 --kv-unified`, AtomicChat LoRA, DFlash 2, CPU vision, GPU 1 free). `vllm/kustomization.yaml` selects the active component (`models/tech2wild-qwen4-35b-a3b-w4a16` and `models/muse-glimmer-15-unbound` remain available for rollback).
- Effort in `chat_template_kwargs.reasoning_effort` must be `low`, `medium`, `high` or `xhigh` for Muse 1.5 (`off` and `none` return HTTP 500 from its Jinja template). Qwen4 accepts `low`, `high`, `xhigh` or `off`.
- Live sampler defaults (`/props`): temperature 1.0, top_p 0.95, top_k 64, min_p 0.05. The Qwen4 rollback uses top_k 20.
- Keep `max_tokens` at 1024 or more: reasoning shares the budget and small caps return empty content.
- Application URL: `http://bifrost.bifrost.svc.cluster.local:8080/v1` (LAN: `https://bifrost.vanillax.me/v1`), model `muse-glimmer-1.5-30b-uncensored`, no key. Bifrost routes to `vllm-service` as provider `llamacpp-nvidia` and `llamacpp-amd-service` (`nemotron-cascade-3-30b-a3b`) as provider `llamacpp-amd`. Deal Scout, News Reader and Radar-ng still call `vllm-service` directly.
- Bifrost drops request fields it does not know (`chat_template_kwargs`, `min_p`) unless the client sends the header `x-bf-passthrough-extra-params: true`. The LAN route adds it; in-cluster clients must send it. It rejects old model aliases (`qwen4-35b-a3b`) with HTTP 400.
- Do not point an app at LiteLLM or Langfuse: `scripts/validate-llm-direct.py` rejects those URLs. LiteLLM is archived in `_archive/litellm`.
- Both LAN hostnames (`vllm.vanillax.me`, `llama.vanillax.me`) remain as direct debug routes to `vllm-service`, whichever engine runs.
- Historical capacity and current client guidance: `docs/domains/ai-gpu/3090-llm-optimization.md`.
  A configured ceiling is not proof of concurrent near-ceiling vision capacity.
- `enable_thinking: false` does nothing on Muse 1.5: it still thinks. Top-level `reasoning_effort: minimal` returns HTTP 400. Send `low` for the least thinking.
- Strata is parked (`replicas: 0`).
- Nothing falls back to the cloud. Hindsight defaults to `llamacpp-amd/nemotron-cascade-3-30b-a3b` through Bifrost. Explicit ChatGPT plan consent switches only extraction to Luna at startup. Hermes helpers, Pi and other Muse clients share the server's 3 slots and one 262,144-token pool, and fail while the GPU node is down.
  Output defaults to 16,384 tokens (`--n-predict`); an explicit `max_tokens` overrides it. The Qwen4 rollback caps every request at 16,384.
  `/v1/models` lists only `muse-glimmer-1.5-30b-uncensored`. Requests that use an old name (`qwen4-35b-a3b*`, `-local`, `-auto`, `inkling-2-mini*`, `qwen3.8-27b*`) still work.

Pi's direct-local settings and launcher are managed in `mitchross/dotfiles`;
keep their explicit high preference unchanged unless requested. Explicit client efforts still win.
`pi-auto` inherits the local server default without forwarding an effort;
its classifier runs the local model at low effort, greedy, 1024 tokens; every tier is the local model, `COMPLEX`/`REASONING` pinned to high.

## GPU Topology

Whole-card allocations, time-slicing disabled, `Recreate` strategy. The active
primary model requests the node's only RTX 3090. The Qwen4 and Muse Unbound rollbacks request
two and cannot schedule; `muse-atomic-q4-llamacpp` is the one-card rollback. The node's
RX 6800 (16 GB) is exposed via `amd-gpu-plugin` (`amd.com/gpu: 1`) and runs
`my-apps/ai/llamacpp-amd` (`nemotron-cascade-3-30b-a3b`, Vulkan Mesa RADV). Strata and ComfyUI remain at zero replicas.
Use committed replica counts and the
[scale-swap runbook](../../docs/domains/ai-gpu/gpu-scale-swap.md).

Do not set `NVIDIA_VISIBLE_DEVICES` or `CUDA_VISIBLE_DEVICES` in GPU workloads;
the device plugin/CDI owns allocation. The `nvidia-powerlimit` utility DaemonSet
is the exception. Keep the **200 W per-card** cap; do not raise it for benchmarks.
The production GPU node has `gpu-worker=true`; the Wi-Fi worker is CPU-only.

## GPU Workload Pattern

Reference `my-apps/ai/comfyui/` for a complete example:

```yaml
spec:
  template:
    spec:
      nodeSelector:
        feature.node.kubernetes.io/pci-0300_10de.present: "true"
        gpu-worker: "true"
      priorityClassName: gpu-workload-preemptible
      tolerations:
      - key: nvidia.com/gpu
        operator: Exists
        effect: NoSchedule
      containers:
      - name: app
        resources:
          requests:
            nvidia.com/gpu: "1"
          limits:
            nvidia.com/gpu: "1"
```

**Large CPU-offloaded LLMs need reserved RAM.** The GPU node also hosts
unrelated workloads and storage; do not assume it is isolated. The declared
vLLM container requests 8 GiB and limits memory to 64 GiB. That limit is not
reserved or free host RAM. Re-check guest allocatable memory, other pod
requests and steady-state usage before any large-model cutover; historical
node measurements are not a current capacity guarantee.

## Debugging GPU

```bash
kubectl get nodes -o json | jq '.items[].metadata.labels' | grep gpu
kubectl get pods -n gpu-operator
kubectl exec -it -n vllm deploy/llamacpp-server -- nvidia-smi
kubectl logs -n vllm deploy/llamacpp-server -f
```
