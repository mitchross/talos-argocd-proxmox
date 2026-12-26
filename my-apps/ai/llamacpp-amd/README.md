# llama.cpp AMD (RX 6800 utility tier)

Runs **Gemma 4 12B IT QAT** (`gemma-4-12b-qat`) on the AMD Radeon RX 6800 (16 GB VRAM) using stock upstream `llama.cpp` with Vulkan (Mesa RADV).
It sits behind **Bifrost** as provider `llamacpp-amd` so small background jobs can stay off the RTX 3090.

## Why this model

| Property | Value |
|---|---|
| Model | `unsloth/gemma-4-12B-it-qat-GGUF` (`gemma-4-12B-it-qat-UD-Q4_K_XL.gguf`) |
| Vision projector | `mmproj-BF16.gguf` (175 MB) |
| Disk footprint | ~6.9 GB on `/var/mnt/ai-model-cache/llamacpp-amd/` |
| Context and slots | 131,072 tokens shared across 4 parallel slots (`q8_0` KV cache) |
| Backend | `ghcr.io/ggml-org/llama.cpp:server-vulkan-b13681` (pinned digest, Mesa RADV `NAVI21`) |
| Endpoint | `http://llamacpp-amd-service.llamacpp-amd.svc.cluster.local:8080` (via Bifrost as `llamacpp-amd/gemma-4-12b-qat`) |

This leaves comfortable VRAM headroom on the 16 GB RX 6800 for KV cache and 4 concurrent requests, with native JSON/structured output and vision support.

## Rollout note

This PR deploys the server and registers `llamacpp-amd` in Bifrost without moving any app traffic yet.
Once the pod is Ready, verify live speed, structured JSON output, and vision before shifting Hindsight, Open WebUI titles, Karakeep, Deal Scout, News Reader, Home Assistant, or Hermes helpers onto it.

## Rollback

Revert this PR to remove `my-apps/ai/llamacpp-amd/` and the `llamacpp-amd` provider in Bifrost. The RTX 3090 (`llamacpp-nvidia`) is untouched.
