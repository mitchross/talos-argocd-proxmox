# AI / GPU Workload Guidelines

## LLM Backend

The Git-declared production backend is **vLLM**, never Ollama. See
[`vllm/README.md`](vllm/README.md) for the pinned checkpoint, staging order,
runtime flags, reasoning/sampling controls and rollback.

- Model ID: `inkling-2-mini`; `thinkingmachines/Inkling-2-Mini` (26B MoE, 3.5B active) in the
  `models/thinkingmachines-inkling-2-mini` component. Qwen3.8-27B components stay as rollback.
- club-3090 Inkling vLLM image, two RTX 3090s with TP=2, BF16 KV, vision, 262,144-token ceiling, DSpark speculation.
- Inkling always reasons. Effort is read only from `chat_template_kwargs.reasoning_effort`
  (minimal/low/medium/high; server default high; `none` is not off).
- Sampler: temperature 1.0, top_p 1.0, top_k 0, min_p 0. No Qwen samplers, no `enable_thinking`.
- Keep `max_tokens` at 1024 or more: reasoning shares the budget and small caps return empty content.
- Application URL: `http://litellm-service.litellm.svc.cluster.local:4000/v1`; authenticate with an ExternalSecret from `litellm/master_key`.
- Direct diagnostic / gateway upstream URL: `http://vllm-service.vllm.svc.cluster.local:8080/v1`.
- Both LAN hostnames (`vllm.vanillax.me`, `llama.vanillax.me`) route to the vLLM
  selector Service.
- Historical capacity and current client guidance: `docs/domains/ai-gpu/3090-llm-optimization.md`.
  A configured ceiling is not proof of concurrent near-ceiling vision capacity.
- Strata is parked (`replicas: 0`); vLLM serves Inkling with `max-num-seqs=8`.
- No LiteLLM route falls back to the cloud (vLLM only); `deepseek-flash` stays defined but unused.
  Hermes helpers, Hindsight, Pi and Open WebUI share vLLM's 8 slots and fail while the GPU node is down.
  Each deployment cap is 8 per LiteLLM pod, not a shared engine-wide admission cap.
  `qwen3.8-27b`, `-local` and `-auto` are temporary aliases to Inkling; remove them once no client sends them.

Pi's direct-local settings and launcher are managed in `mitchross/dotfiles`;
keep their explicit high preference unchanged unless requested. Explicit client efforts still win.
`pi-auto` inherits the local server default without forwarding an effort;
its classifier runs Inkling at low effort, greedy, 1024 tokens; every tier is Inkling, `COMPLEX`/`REASONING` pinned to high.

## GPU Topology

Whole-card allocations, time-slicing disabled, `Recreate` strategy. vLLM
requests both RTX 3090s; Strata is parked;
ComfyUI and SwarmUI remain at zero replicas.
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
      runtimeClassName: nvidia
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
kubectl exec -it -n vllm deploy/vllm-server -- nvidia-smi
kubectl logs -n vllm deploy/vllm-server -f
```
