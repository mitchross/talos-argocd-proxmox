# Single RTX 3090 evaluation

Selecting this component replaces the shared TP2 vLLM process with `llama-server`
(`ghcr.io/ggml-org/llama.cpp:server-cuda-b13681`, pinned by digest; `b13689` has no
published GHCR image). `Recreate` interrupts every client. Three parallel slots
share one unified 262,144-token Q8_0 KV pool (`--parallel 3 --kv-unified`). When the
pool is full, `b13681` pauses a request and recomputes it later (`--kv-unified-preempt`, on by default). The
BF16 projector runs on CPU. `--fit off` and `--no-context-shift` prevent silent
context shrinking, layer offload or sliding-window truncation. `--n-predict 16384`
restores a default output cap when clients omit `max_tokens` (explicit `max_tokens`
still overrides it in llama.cpp).

`--alias muse-glimmer-1.5-30b-uncensored` keeps `/v1/models` advertising `id: "muse-glimmer-1.5-30b-uncensored"`
(in `b13681`, multiple aliases sort alphabetically in a `std::set`, which would
otherwise advertise `inkling-2-mini`). Single-model `llama-server` still answers
requests for legacy names (`qwen4-35b-a3b*`, `inkling-2-mini*`, `qwen3.8-27b*`) on
`/v1/chat/completions`. The Muse 1.5 Jinja template accepts only `low`, `medium`,
`high` and `xhigh` in `chat_template_kwargs.reasoning_effort` (`off` and `none`
return HTTP 500).

This component allocates exactly one whole RTX 3090 (`nvidia.com/gpu: "1"`) and
leaves the second card free. Existing Qwen4 and Muse Unbound weights remain intact
on both the NAS archive and node-local NVMe cache. The new GGUF and BF16 projector
add 20,788,102,912 bytes on each; the regular download and cache-sync hooks stage
both files and verify SHA-256. Do not enable Qwen prestage hooks.

After sync check `/health`, `/props`, `/v1/models`, one visible GPU, the shared
262,144-token unified pool and image projector in logs. Revert the selector
through a PR to restore the previous component (`models/muse-glimmer-15-unbound`
or `models/tech2wild-qwen4-35b-a3b-w4a16`) and verify its health.

A rollback to Qwen4 must also map `medium` back to `high` in
`scripts/pi/qwen-sampling.ts` and `my-apps/ai/open-webui/functions/reasoning-policy-filter.py`.
Qwen4 rejects `medium`.
