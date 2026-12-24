# Single RTX 3090 evaluation

Selecting this component replaces the shared TP2 vLLM process with `llama-server`
(`ghcr.io/ggml-org/llama.cpp:server-cuda-b13681`, pinned by digest; `b13689` has no
published GHCR image). `Recreate` interrupts every client. One slot shares 262,144
tokens between the prompt, images and answer. The BF16 projector runs on CPU.
`--fit off` and `--no-context-shift` prevent silent context shrinking, layer offload
or sliding-window truncation. `--n-predict 16384` restores a default output cap when
clients omit `max_tokens` (explicit `max_tokens` still overrides it in llama.cpp).
In `b13681`, `--alias` stores names in a sorted set, so `/v1/models` advertises
`id: "inkling-2-mini"` with all nine names in `aliases`; single-model `llama-server`
still answers requests for `qwen4-35b-a3b` and every alias, though clients filtering
strictly on `id` (e.g. Open WebUI discovery) may show `inkling-2-mini` during the trial.
Expect different metrics and reasoning semantics even though the aliases and Service remain.

This component allocates exactly one whole RTX 3090 (`nvidia.com/gpu: "1"`) and
leaves the second card free. Existing Qwen4 and Muse Unbound weights remain intact
on both the NAS archive and node-local NVMe cache. The new GGUF and BF16 projector
add 20,788,102,912 bytes on each; the regular download and cache-sync hooks stage
both files and verify SHA-256. Do not enable Qwen prestage hooks.

After sync check `/health`, `/props`, `/v1/models`, one visible GPU, the per-slot
context (`262144`) and image projector in logs. Test two contrasting images, a
streamed tool call, prefix reuse, a near-full multimodal prompt with retrieval keys,
and two concurrent short requests. Stop on truncation, failed vision, OOMs,
persistent queues or incompatible clients. Revert the selector through a PR to
restore the previous component (`models/muse-glimmer-15-unbound` or
`models/tech2wild-qwen4-35b-a3b-w4a16`) and verify its health.
