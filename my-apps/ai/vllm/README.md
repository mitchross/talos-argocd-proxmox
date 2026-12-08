# vLLM: Qwen4-35B-A3B on two RTX 3090s

This page describes the Git-declared inference configuration and how to verify the running service. Qwen4 is the production model; other model components are rollbacks or experiments.

## Start here: active inference

| Setting | Git-declared value |
|---|---|
| Engine | Official Qwen4 preview image, `vllm/vllm-openai:qwen4`, pinned by digest |
| Model | Qwen4-35B-A3B W4A16 + FP8 n-gram table |
| API model | `qwen4-35b-a3b` |
| GPUs | 2 RTX 3090, TP2, 200 W per card |
| Context / slots | 262,144 tokens / 8 sequences |
| KV cache / speculation | BF16 / MTP=1 |
| Prefix cache / Engram | Enabled / local NVMe offload |
| Application endpoint | LiteLLM, `http://litellm-service.litellm.svc.cluster.local:4000/v1` |

The [model picker](kustomization.yaml) selects the [active Qwen4 component](models/tech2wild-qwen4-35b-a3b-w4a16/kustomization.yaml). Kustomize applies that component over the [base Deployment](server/deployment.yaml), replacing its image, arguments and environment. The base's custom Qwen3.8 image is a rollback default, not the active engine.

LiteLLM accepts the old `inkling-2-mini*` and `qwen3.8-27b*` names as compatibility aliases for Qwen4. Use `qwen4-35b-a3b` for new clients. The aliases do not start additional models.
vLLM serves the same names itself, so a client can call it directly with its old name.

To inspect the desired Deployment, run this from the repository root:

```bash
kustomize build my-apps/ai/vllm | yq 'select(.kind == "Deployment" and .metadata.name == "vllm-server") | .spec.template.spec.containers[0] | {"image": .image, "args": .args}'
```

To verify the live Deployment and its pods, use a read-only Kubernetes context:

```bash
kubectl -n vllm get deploy vllm-server -o jsonpath='{.spec.template.spec.containers[0].image}{"\n"}'
kubectl -n vllm get pods -l app=vllm-server -o wide
kubectl -n vllm get pods -l app=vllm-server -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.status.containerStatuses[?(@.name=="vllm-server")].imageID}{"\n"}{end}'
```

Expect the Qwen4 image and a Ready serving pod. If Git and the live Deployment differ, inspect Argo CD sync status before changing any manifests.

## Switch models

1. Open `kustomization.yaml`.
2. Under `components:`, comment out the `ON` line and uncomment the model you want.
3. Open a PR and merge it.

ArgoCD then downloads and verifies the new model, copies it to the GPU node, and restarts vLLM.
Two active lines fail the build on purpose. A model with a different served name also needs its LiteLLM routes changed.

| Folder in `models/` | Model | Notes |
|---|---|---|
| `frozenlock-qwen3.8-27b-int4-autoround` | [INT4 AutoRound](https://huggingface.co/Frozenlock/Qwen3.8-27B-int4-AutoRound) | Qwen rollback. 19 GB. Serves `qwen3.8-27b`. |
| `qwen-qwen3.8-27b-fp8` | [Official FP8](https://huggingface.co/Qwen/Qwen3.8-27B-FP8) | Rollback. 29 GB. |
| `huihui-qwen3.8-27b-abliterated-fp8` | [Abliterated FP8](https://huggingface.co/munekazu/Huihui-Qwen3.8-27B-abliterated-FP8) | Uncensored. 31 GB. Not booted on this image yet. |
| `thinkingmachines-inkling-2-mini` | [Inkling 2 Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini) | OFF, rollback (weights, image and compile cache stay). 20 GB. Serves `inkling-2-mini`. |
| `tech2wild-qwen4-35b-a3b-w4a16` | [Qwen4-35B-A3B W4A16 + FP8 n-gram](https://huggingface.co/Tech2wild/Qwen4-35B-A3B-W4A16-FP8PLE) | ON. 46 GB. Serves `qwen4-35b-a3b`; LiteLLM keeps the `inkling-2-mini*` and `qwen3.8-27b*` names as aliases. See below. |
| `tech2wild-qwen4-35b-a3b-w4a16-mtp1207` | The same with Qwen's 1207 MTP weights, built locally | OFF. A/B candidate; stage it on the NAS first. See [MTP 1207 candidate](#mtp-1207-candidate-opt-in-off). |

To add a model, copy a folder. Then pin the new repo revision and file checksums in its `manifest-patch.yaml`.

## Inkling 2 Mini (rollback)

The `thinkingmachines-inkling-2-mini` component runs club-3090's `vllm/inkling-2-mini-dual-fast` recipe
([compose](https://github.com/noonghunna/club-3090/blob/master/models/inkling-2-mini/vllm-inkling/compose/dual/nvfp4-mxfp8/dspark.yml)).
It swaps the image to `ghcr.io/noonghunna/vllm-inkling-club3090:r2`, a community sm_86 build of an unreleased vLLM commit,
and replaces every flag and env var. Changes from the compose: TP=2 with `--disable-custom-all-reduce` always on (no NVLink),
our offline env, and its own compile-cache folders so Qwen's stay for a rollback.

It was staged before the swap by the same Sync hooks that now stage Qwen4 (see [Qwen4-35B-A3B](#qwen4-35b-a3b-active)).
`tiktoken/tokenizer.model` is left out because `model_cache.py` takes flat names only; `tokenizer.json` was enough.

### Inkling settings for clients

| Setting | Value | Why |
|---|---|---|
| Effort | `chat_template_kwargs.reasoning_effort`: minimal, low, medium or high | The only effort field Inkling reads. The server default is high. `none` is not off. |
| Reasoning | always on | `enable_thinking` and `preserve_thinking` do nothing. |
| Sampler | `temperature` 1.0, `top_p` 1.0, `top_k` 0, `min_p` 0 | Thinking Machines' values. No Qwen samplers. |
| `max_tokens` | 1,024 or more | Reasoning shares the budget; at 64-160 tokens the answer came back empty. |
| Slots | 8 | `--max-num-seqs 8`; each LiteLLM route caps at the same 8. |

Measured live on 2026-11-30: decode about 128-157 tok/s, first token 47 s at 128K and 107 s at 250K,
needle recall correct to 250K, one and two images answered.
Inkling always reasons and can loop, so cap `max_tokens` on agent traffic.

Rollback to Qwen: flip the picker back to the INT4 line, point the LiteLLM `inkling-2-mini*` routes back at
`openai/qwen3.8-27b` (or revert the PRs that moved clients), and restore Qwen's classifier settings.
Qwen's image, weights and compile cache stay on the node.
To remove the parked hooks, revert the PR that added them; the files on the NAS and NVMe stay until deleted by hand.

## Qwen4-35B-A3B (active)

The `tech2wild-qwen4-35b-a3b-w4a16` component runs tonyd2wild's
[2x 3090 recipe](https://github.com/tonyd2wild/Qwen4-35B-A3B-RTX3090) tier 5 (no NVLink, MTP=1, BF16 KV, 262K):
stock `vllm/vllm-openai:qwen4` (vLLM `f247de72`, the unmerged PR vllm#71659) pinned by digest,
and [Tech2wild/Qwen4-35B-A3B-W4A16-FP8PLE](https://huggingface.co/Tech2wild/Qwen4-35B-A3B-W4A16-FP8PLE): INT4 experts,
Qwen's FP8 n-gram table byte for byte, BF16 for the rest. Qwen's own FP8 build is 60 GB and does not fit 2x 24 GB.

Three Sync hooks in `prestage/jobs.yaml` stage it while Inkling serves, without touching the GPUs:

| Job | Wave | Does |
|---|---|---|
| `vllm-prestage-qwen4-download` | -1 | Downloads the 46 GB checkpoint (45 files) to the NAS and verifies each SHA-256. |
| `vllm-prestage-qwen4-sync` | 0 | Copies it to the GPU node's NVMe and writes `.verified-manifest`. |
| `vllm-qwen4-preflight` | 0 | Pulls the 10 GB image to the GPU node. With no GPU, it parses our flags with the image's own `vllm serve` parser and renders a chat with one tool at every OpenAI effort from the staged tokenizer. |

They read `vllm-prestage`, not `vllm-scripts`, so the serving pod keeps its spec and does not restart.
The download and copy hooks run `scripts/prestage_cache.py`, which runs `model_cache.py` but fsyncs and drops the page cache every 256 MiB:
a big file streamed to NFS otherwise fills a 1 GiB hook's memory limit with dirty page cache and gets OOMKilled.
The component's manifest and the `vllm-prestage` copy are the same file, so at the swap the marker already matches and nothing is copied again.
The `tokenizer-compat/` folder and repo extras (READMEs, LICENSE, quantization log, detector script) are left out: flat names only, and vLLM does not read them.

Flags that differ from Inkling:

| Flag | Why |
|---|---|
| `--engram-config.disk_offload true` | The 20.5 GB n-gram table stays in the NVMe files and vLLM reads the rows each step needs, instead of holding it in pod RAM (64 GiB limit). |
| `--gpu-memory-utilization 0.94` | The recipe value: a 386K-token BF16 KV pool, peak 22.4 of 24 GiB per card with a 250K request. |
| `--speculative-config` MTP, 1 token | Fastest without NVLink: 151 tok/s at 1 stream vs 147 at MTP=3 and 113 with MTP off. |
| `--reasoning-effort-map` | Qwen4 knows only `xhigh`, `high`, `low` and `off` and rejects anything else. Top-level `minimal` becomes `none` (no thinking: titles, routers), `medium` becomes `high`, `max` becomes `xhigh`. |
| `--served-model-name qwen4-35b-a3b inkling-2-mini ...` | Nine names: the canonical one first, then every old LiteLLM route name (`-local`, `-auto`, `inkling-2-mini*`, `qwen3.8-27b*`), so clients can drop LiteLLM without renaming. Metrics carry only the first name. The rollback components serve the same nine. |
| `--override-generation-config {"max_new_tokens":16384}` | Output cap for clients that send no `max_tokens`, replacing LiteLLM's default. On this build it is also a ceiling: a request asking for more still gets 16,384 (`get_max_tokens` takes the minimum). Merged with the checkpoint's samplers. |
| `--enable-prefix-caching` | On by default; stated so it stays on. The hybrid layers checkpoint per block, and Hermes resends long system prompts. |
| `--default-chat-template-kwargs {"preserve_thinking":false}` | Hermes replays `reasoning_content`. This keeps it inside the current tool loop and drops older turns'. No default effort: the checkpoint's `high` applies, and a default effort would clash with `enable_thinking=false`. |
| `--trust-remote-code` | The tokenizer is `tokenization_qwen4.py` from the checkpoint, pinned by SHA-256. |

Left out on purpose: `VLLM_USE_RUST_FRONTEND=1` (the recipe sets it, but `--enable-force-include-usage`, which LiteLLM and Langfuse need, lives in the Python server;
A/B it later), `--disable-flashinfer-autotune` (faster boot, slower prefill) and `--kv-cache-dtype nvfp4` (SM89+ only; 3090 is SM86).
Sampling comes from the checkpoint's `generation_config.json` (temperature 1.0, top_p 0.95, top_k 20), the model card's thinking set.

Effort set in `chat_template_kwargs` is not mapped: `minimal` or `medium` there returns an error on Qwen4.
Clients must send `low`, `high`, `xhigh` or `off` there (`low` and `high` work on Inkling too) before the swap.

To swap, flip the picker line and point every LiteLLM route on `vllm-service` (the `inkling-2-mini*` and `qwen3.8-27b*`
aliases and `pi-classifier`) at `openai/qwen4-35b-a3b` in the same PR; the picker test checks them all.
Rollback is reverting that PR, client hooks included; Inkling's image, weights and compile cache stay on the node.
At cutover, refresh the Pi hook on every workstation and `/reload` Pi: a cached copy still sends Inkling's `minimal`/`medium`.

## MTP-only checkpoint refresh (experimental, not deployed)

Qwen's [December 7 MTP update](https://huggingface.co/Qwen/Qwen4-35B-A3B/commit/e45bb9529f2e6c3f4c2c91984926a3e1619f296d)
changes the draft module, not the main model according to Qwen. The active Tech2wild
checkpoint still pins the original quantized weights. Changing the speculative token
count does not install updated MTP weights.

Prefer an immutable, verified Tech2wild refresh if the maintainer publishes one.
Otherwise, the offline candidate builder below reuses the original quantizer for
the new BF16 MTP experts. It preserves the existing W4A16 backbone and FP8 Engram
table and verifies every non-MTP tensor in rewritten shards.

Prerequisites: a verified copy of the existing checkpoint on a scratch machine,
Python with torch, safetensors and huggingface_hub, network access to Hugging Face,
and enough disk for a second 46 GB checkpoint plus the source shards. Do not run
this against the serving NVMe directory as the output. CPU is the default; do not
allocate either production GPU while vLLM owns both cards. Obtain
`quant/quantize_w4a16.py` from the
[original quantizer repository](https://github.com/tonyd2wild/Qwen4-35B-A3B-RTX3090).
The builder checks its exact Git blob before importing it.

Run from the repository root with scratch paths:

```bash
python my-apps/ai/vllm/scripts/build_qwen4_mtp_candidate.py \
  --base /scratch/original-qwen4 \
  --manifest my-apps/ai/vllm/models/tech2wild-qwen4-35b-a3b-w4a16/model-manifest.json \
  --quantizer /scratch/quantize_w4a16.py \
  --out /scratch/qwen4-mtp-1207
```

Expect a verified candidate and `mtp-candidate-report.json`, containing the source
revision, source SHA-256 hashes, changed tensor names and output file hashes.
Stop on any mismatch. An interrupted output directory is not a valid checkpoint.
The report is not a serving manifest; review it before publishing an immutable
checkpoint revision and generating a separate pinned model manifest. Do not
overwrite the baseline or reuse its cache directory.

Before publishing the candidate, run the independent integrity check from the
repository root. It uses only the Python standard library and streams weight
bytes in bounded chunks; no GPU or model import is required.

```bash
python my-apps/ai/vllm/scripts/verify_qwen4_mtp_candidate.py \
  --base /scratch/original-qwen4 \
  --candidate /scratch/qwen4-mtp-1207 \
  --manifest my-apps/ai/vllm/models/tech2wild-qwen4-35b-a3b-w4a16/model-manifest.json
```

Require PASS before staging. This independently checks the pinned baseline,
candidate file hashes, tensor schema, unchanged backbone bytes, and changed
MTP tensor inventory. It does not prove quantization accuracy or GPU performance.

Qualification, in an owner-approved GPU window:

1. Capture the stock MTP=1 baseline on the existing image and checkpoint.
2. Stage the verified candidate under a separate immutable model directory.
3. Keep the image, TP2, BF16 KV, 262144 context, eight slots, 200 W/card,
   prefix caching, sampling, output ceiling and MTP=1 unchanged.
4. Compare old and new MTP=1 with identical Pi and background prompts at
   concurrency 1/2/4/8. Record TTFT, output throughput, draft acceptance,
   completion quality, errors, power and warm-cache behavior.
5. On the candidate only, compare MTP=0/1/2/3. Recheck greedy cold/warm
   answers, tool calls, vision and long context. Do not assume higher draft
   counts improve SM86 throughput.
6. Revert the picker change if correctness or shared-service performance
   regresses. Keep the old checkpoint and compile cache available.

The recurrent v2.2 experiment is separate. Match context, speculation, compile
settings and seeds across stock, T=1 and T=3; do not combine a draft update
with a recurrence change in the same comparison.

## MTP 1207 candidate (opt-in, off)

`models/tech2wild-qwen4-35b-a3b-w4a16-mtp1207` is the production Qwen4 component with one change: the model path.
It serves `Qwen4-35B-A3B-W4A16-FP8PLE-ee8dacf40c7a-mtp-e45bb9529f2e`, built offline by `scripts/build_qwen4_mtp_candidate.py`:
Tech2wild `ee8dacf` with its MTP draft module re-quantized from Qwen
[`e45bb95`](https://huggingface.co/Qwen/Qwen4-35B-A3B/commit/e45bb9529f2e6c3f4c2c91984926a3e1619f296d): 1565 of 2333 `mtp.*` tensors
change (29 BF16 tensors copied, 256 experts x 3 projections INT4 group 32; the 768 `weight_shape` tensors stay). The 42 other files,
including all 11 FP8 Engram shards, `config.json` and the index, are byte-identical to production; only `model-w4a16-00021..23`
differ (tested against `model-manifest.json`). Image, TP2, W4A16, 262144, BF16 KV, 8 slots, prefix caching, MTP=1 and every env var
are production's (tested). 200 W comes from the `nvidia-powerlimit` DaemonSet, which no component changes.

The checkpoint is not on Hugging Face, so the stock download hook cannot fetch it. **Stage it before turning the line on**, or the
download hook 404s and the vLLM sync stops (production keeps serving; turn the line off again).

### Stage (no GPU, no restart)

The built candidate sits in the Hermes pod at `/opt/data/cache/scratch/mtp-1207/out/<directory>`. The NAS copy is a one-off manual copy:
a Job cannot reach Hermes scratch, and an in-cluster rebuild is not guaranteed to reproduce the pinned hashes (a few scale groups
are exact float ties; see the PR). Only the three rewritten shards cross the network; the 42 unchanged files are copied NAS to NAS.

```bash
D=Qwen4-35B-A3B-W4A16-FP8PLE-ee8dacf40c7a-mtp-e45bb9529f2e
kubectl -n vllm run vllm-mtp-stage --restart=Never \
  --image=python:3.15-alpine@sha256:0f9552bb28711333da16915ec146f5e6bb44a7fdac9ced15dc17c2e0206346dd \
  --overrides='{"spec":{"nodeSelector":{"node.vanillax.dev/link":"wired"},"containers":[{"name":"s","image":"python:3.15-alpine@sha256:0f9552bb28711333da16915ec146f5e6bb44a7fdac9ced15dc17c2e0206346dd","command":["sleep","86400"],"volumeMounts":[{"name":"m","mountPath":"/models"}]}],"volumes":[{"name":"m","persistentVolumeClaim":{"claimName":"vllm-download-models"}}]}}'
kubectl -n vllm wait --for=condition=Ready pod/vllm-mtp-stage
# 42 unchanged files, NAS to NAS (cp -n never overwrites; the production directory is only read)
kubectl -n vllm exec vllm-mtp-stage -- sh -c "mkdir -p /models/$D && cd /models/Qwen4-35B-A3B-W4A16-FP8PLE-ee8dacf40c7a && \
  for f in *; do case \$f in model-w4a16-0002[123].safetensors) ;; *) cp -n \$f /models/$D/ ;; esac; done"
# 3 rewritten shards (~7.4 GB) and the build report, from Hermes
tar -C /opt/data/cache/scratch/mtp-1207/out/$D -cf - model-w4a16-00021.safetensors model-w4a16-00022.safetensors \
  model-w4a16-00023.safetensors mtp-candidate-report.json | kubectl -n vllm exec -i vllm-mtp-stage -- tar -C /models/$D -xf -
# Verify every file against the pinned manifest and write .verified-manifest; no file is downloaded when all verify
kubectl -n vllm cp my-apps/ai/vllm/scripts/model_cache.py vllm-mtp-stage:/tmp/model_cache.py
kubectl -n vllm cp my-apps/ai/vllm/models/tech2wild-qwen4-35b-a3b-w4a16-mtp1207/model-manifest.json vllm-mtp-stage:/tmp/m.json
kubectl -n vllm exec vllm-mtp-stage -- python3 /tmp/model_cache.py download --manifest /tmp/m.json --target /models
kubectl -n vllm delete pod vllm-mtp-stage
```

The last `model_cache.py` line must print `Verified checkpoint`. A mismatch tries Hugging Face and fails; fix the copy and rerun.
The NVMe copy needs no manual step: with the line on, the `vllm-cache-sync` hook copies the verified NAS directory to the GPU
node (`/var/mnt/ai-model-cache/vllm/<directory>`, 158 GB free on 2026-12-08) before the Deployment changes, while production serves.

### Benchmark (owner-approved window only)

`benchmarks/ai-realworld-load/tools/mtp_ab_bench.py` records one arm per run against `vllm-service` directly (not LiteLLM, so
`/metrics` is the same server). Identity comes only from live state; there is no operator override. A read-only `kubectl get pods`
must show exactly one Ready pod with a sha256 image digest, TP, max-model-len, max-num-seqs, explicit prefix caching, an MTP
speculative config and no looped plugin; the arm's MTP depth must match the pod's and the `/metrics` draft positions. `/v1/models`
must serve the pod's model path at 262144, and `/metrics` must carry the pod's served name and prefix caching. It measures
single-stream decode tok/s and TTFT, MTP acceptance (`vllm:spec_decode_*` deltas, per draft position), 8-concurrent throughput, a
~200K needle prompt, 5 tool calls and the fixed `compare-prompts.json` set (#4260 hardbench was not merged). A request error, a pod
change during the run, or a missing, reset or draft-less spec-decode delta in either phase marks the arm INCOMPLETE. `compare`
refuses INCOMPLETE arms and any identity difference other than the model path and `num_speculative_tokens` (full argv, env, image
digest). Live traffic also moves the counters, so run when Hermes, Pi and the agents are idle.

| Arm | Picker / change | GPU downtime |
|---|---|---|
| A | production, unchanged (`--arm A`) | none |
| B | swap the ON line to `-mtp1207` | one Recreate: ~4 min warm (23:10 to 23:13 on 2026-12-07), up to ~20 min if the compile cache misses |
| C | in `-mtp1207`, `num_speculative_tokens` 1 to 2 | one restart, likely a cold compile: 5-20 min |
| D | same, 2 to 3 | same as C |
| back | swap the ON line back to production | ~4 min warm |

Each arm runs about 15-20 minutes of load on top. Total: four restarts, roughly 20-60 min without the model, plus about an hour on
candidate weights. Every LiteLLM client fails while the pod boots; there is no fallback. Pick a quiet slot and tell Mitch first.

```bash
cd benchmarks/ai-realworld-load
python3 tools/mtp_ab_bench.py run --arm A --out runs/mtp1207/A.json   # before any change
# PR: picker to -mtp1207; wait for Ready
python3 tools/mtp_ab_bench.py run --arm B --out runs/mtp1207/B.json
# PR: num_speculative_tokens 2; wait for Ready
python3 tools/mtp_ab_bench.py run --arm C --out runs/mtp1207/C.json
# PR: num_speculative_tokens 3; wait for Ready
python3 tools/mtp_ab_bench.py run --arm D --out runs/mtp1207/D.json
python3 tools/mtp_ab_bench.py compare runs/mtp1207/{A,B,C,D}.json
# PR: picker back to production, unless the owner approves a cutover
```

Promote only a win on single-stream and 8-concurrent throughput with equal needle, tool and quality results. Rollback is
the picker line back to `tech2wild-qwen4-35b-a3b-w4a16`; its weights and compile cache never leave the node. Never run a
looped arm (#4219) with MTP, or this candidate with the looped plugin.

## Looped Qwen4 (test only, off)

This is route B′ from #4219. The two test model entries are off. The picker separately controls staging hooks; staging alone does not activate a recurrent model:

| Entry | What it is |
|---|---|
| `looped-prestage` | Stages the plugin and adapter, then runs a report-only check. Not a model. |
| `models/tech2wild-qwen4-35b-a3b-w4a16-control` | The stock control: the active Qwen4 component with MTP off and 131072 context. |
| `models/tech2wild-qwen4-35b-a3b-w4a16-looped` | The control plus the [LoopedQwen-next](https://github.com/jasontitus/loopedqwen-next) vLLM plugin and the [Looped-Qwen4-35B-A3B](https://huggingface.co/sliderforthewin/Looped-Qwen4-35B-A3B) adapter. |

Both the plugin and the adapter are pinned by commit and SHA-256:

- plugin: `jasontitus/loopedqwen-next@4345f541`, the three files of `vllm_looped_qwen4_exp/`
- adapter: `ckpt_best_alesha_v3` at HF revision `7b08957d`

**Staging is a separate opt-in component of Sync hooks.** Check the picker for its current state. When it is on, its three Jobs are
`Sync` hooks with `BeforeHookCreation` in wave 10, after the stock hooks and `vllm-server` (wave 1), as the root `CLAUDE.md` requires for every Job.
The scripts report a failed download or verify and exit 0; the looped pod's init containers wait on the verified markers anyway.
An OOM, mount failure or deadline can still fail the hook and so the sync; that is accepted because `looped-prestage` is only on for the test window.
The copy Job and the check wait for the download's verified marker themselves.

The looped files sit in their own `vllm-looped` ConfigMap. `vllm-prestage` and the stock hooks are exactly as before.

The pod gets the plugin package from the NVMe through `PYTHONPATH`, with a small dist-info from `vllm-looped` so vLLM finds the entry point.
Nothing is pip installed and nothing is downloaded at boot. With `VLLM_LOOPED_CKPT` set, the plugin re-registers
`Qwen4MoeForConditionalGeneration` (this checkpoint's architecture) as its looped subclass of the image's `Qwen4ExpForConditionalGeneration`.
There is deliberately no `--hf-overrides` rename: vLLM picks the Qwen4 tokenizer mode, engram `ple_layer_ids` and other Qwen4 paths by that exact name.
The plugin moves vLLM's compile cache to `~/.cache/vllm/loop_T<passes>_ctrl0`, so the looped component persists all of `~/.cache/vllm`
under `qwen4-looped/` on the compile-cache volume. Every pass count compiles cold once.
The looped arm alone runs `--compilation-config '{"mode": 0, "cudagraph_mode": "FULL_DECODE_ONLY"}'`, as the [plugin README](https://github.com/jasontitus/loopedqwen-next/blob/4345f54100f73733b89874a7d5e58fc77f777e22/README.md) recommends: no Dynamo trace of the unrolled layers (72 at T=3), one whole-model decode CUDA graph.

**Context and passes.** All three arms (control, T=1 and T=3) serve `--max-model-len 131072`, per #4219.
T=3 keeps about 1.8x the KV per token (an estimate), so 262144 would not boot, and the comparison is only fair at one length.
That is why the stock arm is the `-control` component and not prod: prod stays at 262144 with MTP, unchanged.
The harness reads `max_model_len` from `/v1/models`, refuses to record a server at any other length, and marks a compare across lengths INCOMPLETE.
The looped component ships at T=1 (`VLLM_LOOPED_NUM_PASSES: "1"`). For the T=3 arm, change only that value to `"3"`.

**Test window.** The test pod needs both GPUs, so for the window it replaces the stock pod:

- Hindsight, Pi, Home Assistant, radar-ng and every other AI call through LiteLLM fails while it boots (cold compile, tens of minutes).
- There is no DeepSeek or other fallback.
- Pick a quiet slot, about 5 a.m. Eastern, and tell Mitch first.

LiteLLM routes need no change, because the first served name is still `qwen4-35b-a3b`.
The extra served name (`qwen4-35b-a3b-control` or `qwen4-35b-a3b-looped`) tells the harness which build answered.

**Order.** Each step is its own PR, and each one is undone by a revert:

1. **Stage, with no window.** Uncomment `looped-prestage`. Wait for `vllm-looped-download`, `vllm-looped-sync` and
   `vllm-looped-preflight` to complete, and read `kubectl -n vllm logs job/vllm-looped-preflight`.
   Stock keeps serving the whole time.
2. **Stock control, in the window.** Swap the stock line for `-control`. Then run
   `looped_quality_gate.py parity --arm stock` and `run --arm stock`
   ([tool](../../../benchmarks/ai-realworld-load/tools/looped_quality_gate.py)).
3. **T=1, all of it before touching the pass count.** Swap `-control` for `-looped`, keeping `looped-prestage` on (the pod mounts `vllm-looped`).
   Run `parity --arm t1`, then `compare` it with the stock control. Only PASS continues: FAIL is a real difference, and INCOMPLETE
   means an error, a missing or empty answer, a different length or the wrong build, so rerun that arm. If T=1 does not boot, or does not
   match, stop. Do not patch the plugin: return to stock and move on to route B or A.
   Still at T=1, run `run --arm t1 --seeds 1,2,3` over about 20 real Pi coding tasks (`workloads/looped-pi-tasks.json`, in the
   format of `looped-pi-tasks.example.json`).
4. **T=3.** Only now set `VLLM_LOOPED_NUM_PASSES: "3"` and wait for the new pod. Run `run --arm t3 --seeds 1,2,3` on the same tasks
   and weights. Then `compare t1.json t3.json` gives paired wins and losses per seed and the cap-truncation rate. If T=3 shows no
   paired gain, record it and return to stock.

   The harness enforces the arm label. `stock` must be answered by the `-control` build, and `tN` by the `-looped` build at N passes.
   It reads the pass count with a read-only `kubectl get pods`, and that must find exactly one `vllm-server` pod, Ready and not
   terminating, with an integer `VLLM_LOOPED_NUM_PASSES`. Anything else (two pods, a pod being replaced, a missing or bad value)
   refuses the run, and `--expect-passes` cannot override it: wait for the rollout to finish. Only when kubectl itself can't ask
   (missing, no auth, API down) may `--expect-passes N` stand in. A result with the wrong build, or a missing or wrong pass count, is
   refused when recording and is INCOMPLETE in `compare`.
5. **Rollback.** Put the stock line back. The stock image, weights and compile cache never left the node.
   Turn `looped-prestage` off afterwards: the staged files stay on disk; the finished hook Jobs stay until deleted.

## How to reach it

- Apps: LiteLLM at `http://litellm-service.litellm.svc.cluster.local:4000/v1`. Telemetry needs this path.
- Diagnostics only: `http://vllm-service.vllm.svc.cluster.local:8080/v1`, `https://vllm.vanillax.me/v1` or `https://llama.vanillax.me/v1`.

Gateway wiring: [model catalog](../../../docs/domains/ai-gpu/model-catalog.md).

## Qwen (rollback)

These settings apply only to the Qwen3.8 rollback components. The base `server/deployment.yaml` holds them; the active Qwen4 component replaces the image, arguments and environment.

### Settings that bite

| Setting | Value | Why |
|---|---|---|
| GPU memory | `0.90` | At startup, the log must show at least 262,144 KV tokens. Otherwise, raise it to `0.92` in Git. Never cut context. |
| Context | 262,144 tokens | This is the native limit. Going past it needs YaRN; do not enable it. |
| Slots | 16 | The KV pool, not the slot count, limits real load. |
| Attention | FlashInfer | Triton rejects FP8 KV cache on 3090s. |
| Speculation / MTP | off | Long sessions crash it (vLLM #50021). Turn it on only after a long-session test passes. |
| INT4 activations | `VLLM_HUMMING_INPUT_QUANT_CONFIG={"dtype":"int8"}` | The boot log must show `[humming-w4a8] effective activations a_dtype=int8`. |
| `VLLM_MARLIN_INPUT_DTYPE` | never set | vLLM v0.34 refuses to start with it. |
| Power | 200 W per card | Do not raise it. |

The image is `ghcr.io/mitchross/vllm-qwen38-dualfast`, built in homelab-images.
Its fixes and the reasoning template are baked in, and nothing patches at boot.

### Thinking

The Qwen server thinks by default at `xhigh` effort, with a 16,384-token cap. The cap stops Qwen from overthinking.

| Client sends in `chat_template_kwargs` | Result |
|---|---|
| nothing | thinking, `xhigh` |
| `{"enable_thinking":true,"reasoning_effort":"low"}` | short thinking (4,096 cap) |
| `{"enable_thinking":true,"reasoning_effort":"medium"}` | thinking (16,384 cap) |
| `{"enable_thinking":false,"preserve_thinking":false}` | no thinking. Also send the off sampler below. |

| Sampler | Thinking | Off |
|---|---:|---:|
| `temperature` | 1.0 | 0.7 |
| `top_p` | 0.95 | 0.8 |
| `top_k` | 20 | 20 |
| `min_p` | 0.0 | 0.0 |
| `presence_penalty` | 0.0 | 1.5 |
| `repetition_penalty` | 1.05 | 1.0 |

The thinking switch alone does not change the sampler, so send all six "off" values.
When you change `repetition_penalty`, change the server, Open WebUI and Pi together.
The Pi setup lives in the [Pi guide](../../../docs/domains/ai-gpu/pi-agent-local-dev.md).

## How the model reaches the GPU

1. A download Job saves the pinned files to the NAS (`192.168.10.133:/mnt/ai-pool/vllm`). It checks each file's size and SHA-256.
2. A cache-sync Job copies them to the GPU node's NVMe. It then writes `.verified-manifest`.
3. vLLM waits for that marker, then loads the model from local disk, offline.

Later syncs skip the re-check while the marker matches. To force a full re-check, delete `.verified-manifest` and sync.
Nothing is ever pruned, so old models stay on the NAS and NVMe.

## Check it works

```bash
kubectl -n vllm get jobs,pods
kubectl -n vllm logs deploy/vllm-server --tail=200   # look for the KV token count and DSpark
kubectl -n vllm port-forward svc/vllm-service 18000:8080
curl -fsS http://127.0.0.1:18000/v1/models
curl -fsS http://127.0.0.1:18000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"qwen4-35b-a3b","messages":[{"role":"user","content":"What is 19 + 23?"}],"max_tokens":2048,"reasoning_effort":"minimal"}'
```

Expect `42`. Then try one image, one tool call and each reasoning effort.
Stop if you see a hash failure, too few KV tokens, OOM or Xid errors, or broken tool or image output.
Do not turn on MTP to fix a failing setup.

Capacity history: [3090 LLM optimization](../../../docs/domains/ai-gpu/3090-llm-optimization.md).
