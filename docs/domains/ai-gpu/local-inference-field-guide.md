# Local inference field guide

Which Muse profile can read a screenshot and call a tool on each machine?
The Talos profile runs through [Bifrost](index.md). The workstation settings and the isolated QEngine trial do not change the cluster.

## Choose the profile

| Machine | Model and image path | Context and concurrency |
| --- | --- | --- |
| Talos, one 24 GiB RTX 3090 at 200 W | Meta INT4 with the AtomicChat Uncensored LoRA, DFlash 2 and a CPU image projector | Three slots share 262,144 tokens. Check the [Pi Roam client limit](pi-roam.md) separately. |
| CachyOS, one 24 GiB RTX 3090 | Muse Glimmer 1.5 30B Unbound INT4-Q4_K on Strata, with GPU vision and DFlash 2 | Start with one active slot and 262,144 configured tokens. Check the engine log. |
| M3 Max, 36 GB unified memory, proposed | The same Unbound GGUF with its INT4 projector, through oMLX and Splash | Start with one request and 65,536 tokens. Check the fitted limit before testing 131,072 or 262,144. |

The **projector** converts images into inputs the model can use.
A client must also send the image. In Pi, check that the selected model lists `image` in its `input` array.

### Check which model is loaded

Use one refusal-reducing modification per test. A quantization label such as INT4 describes storage precision.
It says nothing about refusal behavior. An uncensored model can still refuse a request.

- On Talos, check the [active component](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/kustomization.yaml) and [server arguments](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/models/muse-int4-dflash-llamacpp/kustomization.yaml).
  The [manifest](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/models/muse-int4-dflash-llamacpp/manifest-patch.yaml) pins the base, adapter, projector and drafter.
  The [AtomicChat adapter](https://huggingface.co/AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF) changes the standard model at load time.
- On the workstations, select [nokeepai's Unbound GGUF](https://huggingface.co/nokeepai/Muse-Glimmer-1.5-30B-Unbound-GGUF).
  Its weights already include the behavior change. Leave extra adapters off.
- For QEngine, verify that the server selected the intended steering vector by default.
  Steering changes activations during generation. Loading the vector alone does not select it.

Check file hashes against the publisher's revision before reusing a local download.
The workstation target is `Muse-Glimmer-1.5-30B-Unbound-INT4-Q4_K.gguf`.
The projector is `mmproj-Muse-Glimmer-1.5-30B-INT4.gguf`.

## Check vision before a long run

Use Python 3.10 or later on the machine running an isolated OpenAI-compatible server.
Save its profile first. Keep it bound to loopback.
The [probe](https://github.com/mitchross/talos-argocd-proxmox/blob/main/benchmarks/ai-realworld-load/tools/muse_vision.py) sends three synthetic pictures and requests a tool call for each.
It reads no personal images and executes no tools.

Run this from the repository root. Replace the port and model ID with the local server's values from its settings and `/v1/models`.
If authentication is required, supply `MUSE_PROBE_API_KEY` through the local secret manager.

```bash
python3 benchmarks/ai-realworld-load/tools/muse_vision.py \
  --port 8000 --model muse-glimmer-1.5-30b-uncensored
```

Expect `A PASS`, `B PASS`, then `A PASS`. The prompt stays fixed while the two halves of the picture change color.
The elapsed time includes the entire response. It cannot establish a cache hit or time to first token.

1. Stop on an unknown model ID. Check the selected backend and exact alias.
2. If the colors are wrong, send an image directly and check the projector log.
3. If the model describes the colors without a tool call, check the template and tool parser.
4. In Pi, attach a screenshot with a fresh code. Request a second screenshot through a tool.
5. Verify both codes in a streamed conversation. Repeat in a fresh chat with different pictures.
6. Stop on a missing image, stale answer, invalid arguments, truncation or restart. Return to the saved profile.

## Check the workstation settings

### CachyOS

The 2026-12-28 desktop run used Strata 0.2.44, Glimmer 0.1.94 and CUDA 13.
The engine logged one slot while the UI displayed three.
[Strata uses the engine count](https://github.com/Niko1221/Strata/blob/v0.2.44/terminal/serve/server.py#L1263-L1277).
The largest observed count was 193,532 tokens.

| Median across 23 turns | Reading | Writing | First token |
| --- | ---: | ---: | ---: |
| Unbound INT4 with GPU vision | 628 tokens/s | 87.6 tokens/s | 1.72 s |

A separate llama.cpp b13713 run used the Uncensored LoRA and a 131,072-token limit.
Its median was 132 generated tokens/s across 19 different requests. The two runs cannot rank the engines.

1. Keep the custom profile and `dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` draft.
2. Match the run's Q4_1 global cache, FP16 sliding window, temperature 1.0, top-p 0.95, top-k 64 and medium thinking.
3. Compare [Strata 0.2.47 with Glimmer 0.1.99](https://github.com/Niko1221/Strata/releases/tag/v0.2.47) using the same prompts and files.
4. Check `parallel`, `slot_cache_mib`, vision mode and actual reused tokens in the engine log.
5. Resume one image conversation after a different one. If parking is disabled, compare 4,096 MiB of host cache when RAM permits.

For a [Forge comparison](https://github.com/ApatheticMioz/glimmer-forge/blob/v0.3.9/src/cli/serve.rs#L218-L245), keep Unbound alone.
The packaged P3 profile adds Spellbreak. Forge 0.3.9 can park the projector below 3,000 MiB free at encoder load.
Verify placement after loading the model and drafter.

### M3 Max

Use [oMLX's Splash integration](https://github.com/jundot/omlx/blob/v0.8.9/docs/Splash.md) on a supported macOS version.
Select the external Splash engine. Pair the GGUF with its INT4 projector and `meta-models/Muse-Glimmer-1.5-30B-assistant`.
[Splash ignores GGUF drafts](https://github.com/incoai/splash/blob/1.9.3/docs/models.md#gguf-targets).
It can serve Muse as text only when the projector is missing. Confirm vision with the probe.

Start with INT8 KV and automatic activation precision.
[Splash's memory figures](https://github.com/incoai/splash/blob/1.9.3/docs/server.md#L374-L389) imply about 1.68 GiB of KV at 262,144 tokens.
Media can use about 3.4 GB beyond the memory limit. Leave room for macOS, weights, the assistant and working buffers.
Read the actual context limit from the worker. Stop increasing it if memory pressure persists or swap keeps growing.

## Evaluate steered Muse outside the cluster

This trial requires a separate, available 24 GiB RTX 3090.
Do not start a second model alongside the Talos service.
Use the [single-card Club-3090 profile](https://github.com/noonghunna/club-3090/blob/4e21ce4e917bffdf9aa078603be660a6aee5c2af/models/muse-glimmer-1.5-30b/qengine/compose/single/meta-qat-int4/dflash2.yml)
and [matching vector manifest](https://github.com/noonghunna/club-3090/blob/4e21ce4e917bffdf9aa078603be660a6aee5c2af/scripts/lib/profiles/steering-vectors.json).
Use the pinned QEngine 2.7.3 vision image and the profile's Meta INT4 checkpoint and assistant.
Its format differs from the workstation GGUF files.

| Club launcher setting | Trial value |
| --- | --- |
| `BIND_HOST` | `127.0.0.1` |
| `VISION` | `1` |
| `REASONING_EFFORT` | `low` to match the Talos benchmark and leave room for the tool call |
| `STEERING` | `muse-glimmer-1.5-30b-refusal` |
| `QE_MAX_SEQS` | `3` to compare with Talos |
| `QE_EXTRA_ARGS` | `--max-ctx 262144` |

Run this from the repository root against the direct QEngine port.
The Club gateway's steered alias does not configure Bifrost.

```bash
python3 benchmarks/ai-realworld-load/tools/muse_vision.py \
  --port 8267 --model muse-glimmer-1.5-30b --qengine
```

Expect healthy vision and the default vector before and after the three image requests.
[HTTP 200 can accompany a broken encoder](https://github.com/bpx03/QEngine/blob/v2.7.3/server/core/app.py#L57-L85).
Check the reported request limit, slot count and total KV capacity against the intended trial.
Stop on a mismatch. The probe checks configuration and tool output, not the refusal rate or long-context accuracy.

## Decide whether to raise the client limit

Use an isolated copy of the [Talos profile](3090-llm-optimization.md).
One slot can use the entire pool. With images, the [scheduler](https://github.com/ggml-org/llama.cpp/blob/b13681/tools/server/server-slot-sched.cpp#L1135-L1161)
has fewer requests it can preempt. [An exhausted cache can fail active requests](https://github.com/ggml-org/llama.cpp/blob/b13681/tools/server/server-context.cpp#L5105-L5148).

1. Place fresh codes at 5%, 50% and 95% of a long document. Put a fourth code in a screenshot.
2. Count the template, tools and image in the input. Start at 232K input and reserve 16K for the reply.
3. Require all four answers and no truncation. Repeat with a different screenshot.
4. Test one 180K input with 16K reserved and two 24K inputs with 4K reserved each.
   The total is 252K, where 1K means 1,024 tokens.
5. Check first-token time for the smaller jobs, warm reuse and [server errors](ai-observability.md).
6. Keep the client limit until a dedicated route or admission control protects other users.

Stop the isolated server after testing. No Argo CD sync, service change or production route is part of this procedure.
