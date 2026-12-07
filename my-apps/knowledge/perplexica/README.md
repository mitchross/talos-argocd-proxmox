# Perplexica / Vane

The OpenAI-compatible provider keeps its stable `llama-cpp-cluster` ID. This ID is a key,
not a backend name. The model key is `qwen4-35b-a3b` through LiteLLM; a browser that saved
an older key falls back to the provider's first model.
The bootstrap merges the Git-owned provider/search catalog into the persistent
configuration. It preserves user preferences and unrelated UI-added providers and search fields. It also moves additional saved providers that use either legacy local backend URL to LiteLLM. It injects the gateway credential
from the namespace-local `perplexica-litellm` External Secret and writes the
configuration with mode 0600. The committed seed has no credential.

Vane reads the persisted provider configuration; changing only `OPENAI_BASE_URL`
and `OPENAI_API_KEY` would leave the saved endpoint active. Rerunning the init
container updates the persisted key/endpoint on every rollout. Secret rotation
requires a Git-declared pod rollout because the application reads its config at
startup. Local Transformers embeddings and SearXNG remain unchanged.

After rollout, run a search and check its calls in
[AI observability](../../../docs/domains/ai-gpu/ai-observability.md).

## Backup permissions

`config.json` is root-owned with mode `0600`; the database is group-readable by GID 568.
Backup and restore movers use UID 0 / GID 568 under the [root-owned data exception](../../../docs/domains/storage/kopiur-mover-permissions.md).
This grants no extra capabilities and requires no ownership rewrite.
Existing Kopiur schedules run backups; rollout verification checks the native controller results.
