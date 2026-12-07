# Open WebUI

Self-hosted ChatGPT-style frontend for the cluster's local AI stack.

## Active wiring

```text
https://open-webui.vanillax.me
        |
        v
Open WebUI
  |-- LiteLLM -> vLLM -> qwen4-35b-a3b (chat / reasoning / tools / vision)
  |-- SearXNG   -> web search
  |-- MCPO      -> MCP-backed tools
  |-- ComfyUI   -> image generation (parked while vLLM owns both GPUs)
  `-- local CPU SentenceTransformer / Whisper -> RAG + STT
```

The canonical LLM connection is:

- endpoint: `http://litellm-service.litellm.svc.cluster.local:4000/v1`
- model: `qwen4-35b-a3b`
- effective server context ceiling: `262144`, shared with reasoning/output

`open-webui-configmap.env` is the source of truth. Persistent Open WebUI model
configuration is disabled, so GitOps values win over stale connection settings
stored in the database.

## Current model profile

| Role | Value |
|---|---|
| Chat/default | `qwen4-35b-a3b` |
| Vision | `qwen4-35b-a3b` |
| Task/title model | `qwen4-35b-a3b` |
| Backend | club-3090 Inkling vLLM image (`my-apps/ai/vllm/README.md`) |
| Target | Thinking Machines Inkling 2 Mini (26B MoE, 3.5B active) |
| Server context ceiling | 262,144 |
| Speculation | DSpark |
| KV | BF16 |
| Vision | Native encoder |

Inkling always reasons; the server and this client default to **high** effort.
`functions/reasoning-policy-filter.py` sends `chat_template_kwargs.reasoning_effort` as
minimal, low, medium or high. WebUI's off/none map to minimal (Inkling has no
off switch), xhigh/max map to high, and unknown efforts fail instead of
silently changing modes. Qwen's `enable_thinking`/`preserve_thinking` kwargs are
removed because Inkling's template ignores them.

The filter normalizes both top-level and `extra_body` forwarding shapes to
matching chat-template kwargs and top-level effort. Keeping the top-level key
stops later WebUI model defaults from restoring a stale effort. Canonical
kwargs take precedence over nested kwargs when both exist. For the `qwen4-35b-a3b*`
routes and the temporary `inkling-2-mini*` and `qwen3.8-27b*` aliases, the filter applies the
Qwen4 sampler (temperature 1.0, top_p 0.95, top_k 20, min_p 0, no
penalties) and overrides stale per-chat sampler values. It leaves other models
and messages/tools/images/history untouched.

The stored function ID `qwen_non_thinking_default` is deliberately retained:
the PostSync loader updates that existing global function in place under the
name **Inkling Reasoning Policy**. Renaming the ID would leave the old global
filter active beside the new one. Verify the loaded function after sync, then
test a fresh conversation and an existing one.

## Date/time grounding

`DEFAULT_SYSTEM_PROMPT` injects `{{CURRENT_DATE}}`, `{{CURRENT_WEEKDAY}}`, and
`{{CURRENT_TIMEZONE}}` so the model does not have to guess the current date. Exact
current time, timezone conversion, and calendar arithmetic should use the
`mcpo-time` tool.

Do not add `{{CURRENT_TIME}}` or `{{CURRENT_DATETIME}}` to the persistent system
prompt. Open WebUI resolves them on every request, which changes the prompt prefix
and hurts KV/prefix reuse on long conversations. The date-only variable
changes once per day.

## Features

- Web search: SearXNG (`WEB_SEARCH_*`, `SEARXNG_QUERY_URL`).
- RAG: local CPU embeddings, hybrid BM25/vector retrieval.
- Tools: MCPO endpoints from `OPENAPI_API_ENDPOINTS`.
- Vision: the same `qwen4-35b-a3b` model; no separate vision LLM.
- Image generation: ComfyUI, separate from the chat model.
- Voice: local Whisper STT; configured TTS remains OpenAI-compatible.

## Important env settings

- `ENABLE_PERSISTENT_CONFIG=False`: GitOps model/backend settings stay authoritative.
- The obsolete `CONTEXT_WINDOW=65536` environment variable was removed. The
  audited installed Open WebUI Python backend does not read it. It was not a
  reliable client cap and did not change vLLM's 262144-token limit. Per-chat
  history and output budgets still need to fit that server ceiling.
- `DEFAULT_MODELS`, `VISION_MODELS`, `TASK_MODEL`, `TASK_MODEL_EXTERNAL`: all `qwen4-35b-a3b`.
- `AIOHTTP_CLIENT_TIMEOUT=1800`: matches long-generation Gateway timeouts.
- `ENABLE_AUTOCOMPLETE_GENERATION=False`: avoids constant background LLM traffic.
- `USE_CUDA_DOCKER=false`: Open WebUI stays CPU-only; vLLM owns both RTX 3090s.

## Debugging

Check the backend directly before blaming the UI:

```bash
kubectl -n vllm get pods
kubectl -n vllm logs deploy/vllm-server --tail=200
kubectl -n vllm exec deploy/vllm-server -- nvidia-smi
curl -s https://llama.vanillax.me/v1/models
```

Then confirm the UI pod received the rendered ConfigMap:

```bash
kubectl -n open-webui get pods
kubectl -n open-webui describe deploy/open-webui
```

## GPU ownership

Open WebUI itself does not request a GPU. vLLM requests both RTX 3090s; image
generation remains parked. Use the GPU scale-swap runbook before changing
ownership.
