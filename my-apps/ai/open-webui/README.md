# Open WebUI

Self-hosted ChatGPT-style frontend for the cluster's local AI stack.

## Active wiring

```text
https://open-webui.vanillax.me
        |
        v
Open WebUI
  |-- Bifrost   -> llama-server -> muse-glimmer-1.5-30b-uncensored (chat / reasoning / tools / vision)
  |-- SearXNG   -> web search
  |-- MCPO      -> MCP-backed tools
  |-- ComfyUI   -> image generation (parked while vLLM owns both GPUs)
  `-- local CPU SentenceTransformer / Whisper -> RAG + STT
```

The canonical LLM connection is:

- endpoint: `http://bifrost.bifrost.svc.cluster.local:8080/v1`
- model: `muse-glimmer-1.5-30b-uncensored`
- authentication: `no-key` is a placeholder, not a credential. Bifrost routes to the internal RTX 3090 backend without API-key enforcement.
- monitoring: Bifrost metrics (`bifrost_*`) plus native backend metrics; requests no longer pass through LiteLLM or Langfuse.
- effective server context ceiling: `262144`, shared with reasoning/output

`open-webui-configmap.env` is the source of truth. Persistent Open WebUI model
configuration is disabled, so GitOps values win over stale connection settings
stored in the database.

## Current model profile

| Role | Value |
|---|---|
| Chat/default | `muse-glimmer-1.5-30b-uncensored` |
| Vision | `muse-glimmer-1.5-30b-uncensored` |
| Task/title model | `muse-glimmer-1.5-30b-uncensored` |
| Backend | `llama-server` on one RTX 3090 ([configuration](../vllm/README.md)) |
| Target | Muse Glimmer 1.5 30B INT4 with AtomicChat LoRA and DFlash 2 (trial) |
| Server context ceiling | 262,144, shared by 3 slots |
| Vision | INT4 checkpoint projector on CPU |

The reasoning policy filter defaults to high effort. It maps off, none and minimal to low,
because Muse 1.5 cannot turn thinking off, and max to xhigh. Low, medium, high and xhigh pass through.
The filter normalizes chat-template kwargs and top-level effort. It applies the Qwen4
sampler (temperature 1.0, top_p 0.95, top_k 20, min_p 0, neutral penalties).
Canonical kwargs take precedence over nested kwargs.

The server defaults to 16,384 output tokens when a client sends no `max_tokens`.
An explicit value overrides it. Keep client output budgets within the server's context ceiling.

The stored function ID `qwen_non_thinking_default` is deliberately retained:
the function loader updates that existing global function in place under the
name **Qwen4 Reasoning Policy**. Renaming the ID would leave the old global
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
- Reddit links: `functions/reddit-links-filter.py` tells the model to open them through Redlib at `reddit.vanillax.me`.
  `WEB_FETCH_FILTER_LIST` blocks every private address except Redlib's gateway, `192.168.10.53`. If that address changes, update the list.
  The filter is stored in the database, so a Git revert does not remove it. Turn off **Reddit Links via Redlib** under Admin Panel > Functions too.
- RAG: local CPU embeddings, hybrid BM25/vector retrieval.
- Tools: MCPO endpoints from `TOOL_SERVER_CONNECTIONS`.
- HAR analysis: `functions/har-analyzer-function.py` adds a forensic report for the newest `.har` upload in the chat.
  The original file stays searchable. A report at the 350,000-character limit is about 120K tokens, so the first answer can take minutes.
- Vision: the same `muse-glimmer-1.5-30b-uncensored` model; no separate vision LLM.
- Image generation: ComfyUI, separate from the chat model.
- Voice: local Whisper STT; configured TTS remains OpenAI-compatible.

## Important env settings

- `ENABLE_PERSISTENT_CONFIG=False`: GitOps model/backend settings stay authoritative.
- The obsolete `CONTEXT_WINDOW=65536` environment variable was removed. The
  audited installed Open WebUI Python backend does not read it. It was not a
  reliable client cap and did not change vLLM's 262144-token limit. Per-chat
  history and output budgets still need to fit that server ceiling.
- `DEFAULT_MODELS`, `VISION_MODELS`, `TASK_MODEL`, `TASK_MODEL_EXTERNAL`: all `muse-glimmer-1.5-30b-uncensored`.
- `ENABLE_TOOL_SEARCH=True`: every tool stays available, but large tool schemas load only when the model searches for them.
  `TOOL_SEARCH_ALWAYS_LOADED` keeps web search, page fetch, time and attached-file search tools loaded. Add a tool's exact name there if the model misses it.
- `AIOHTTP_CLIENT_TIMEOUT=1800`: matches long-generation Gateway timeouts.
- `ENABLE_AUTOCOMPLETE_GENERATION=False`: avoids constant background LLM traffic.
- `USE_CUDA_DOCKER=false`: Open WebUI stays CPU-only.

## Debugging

Check the backend directly before blaming the UI:

```bash
kubectl -n vllm get pods
kubectl -n vllm logs deploy/llamacpp-server --tail=200
kubectl -n vllm exec deploy/llamacpp-server -- nvidia-smi
curl -fsS https://bifrost.vanillax.me/v1/models
```

Then confirm the UI pod received the rendered ConfigMap:

```bash
kubectl -n open-webui get pods
kubectl -n open-webui describe deploy/open-webui
```

After sync, confirm `muse-glimmer-1.5-30b-uncensored` is listed in Open WebUI. Test a new chat, an existing chat,
tool calling, vision, title generation and voice separately. The direct chat
endpoint does not provide TTS. Revert this change if required functionality fails.

## GPU ownership

Open WebUI itself does not request a GPU. The model server requests one RTX 3090;
image generation remains parked. Use the GPU scale-swap runbook before changing
ownership.
