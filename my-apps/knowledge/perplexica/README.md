# Perplexica / Vane

The OpenAI-compatible provider keeps its stable `llama-cpp-cluster` ID. This ID is a key,
not a backend name, so saved selections keep working while `muse-glimmer-1.5-30b-uncensored` is served
by vLLM directly.
The bootstrap merges the Git-owned provider/search catalog into the persistent
configuration. It preserves user preferences and unrelated UI-added providers and search fields. It also moves additional saved providers that use the llama.cpp or LiteLLM URL to vLLM. vLLM has no auth,
so the key is the placeholder `no-key`. The configuration is written with mode 0600.

Vane reads the persisted provider configuration; changing only `OPENAI_BASE_URL`
and `OPENAI_API_KEY` would leave the saved endpoint active. Rerunning the init
container updates the persisted key/endpoint on every rollout. Local Transformers embeddings and SearXNG remain unchanged.

After rollout, run a search and confirm an answer comes back.

## Backup permissions

`config.json` is root-owned with mode `0600`; the database is group-readable by GID 568.
Backup and restore movers use UID 0 / GID 568 under the [root-owned data exception](../../../docs/domains/storage/kopiur-mover-permissions.md).
This grants no extra capabilities and requires no ownership rewrite.
Existing Kopiur schedules run backups; rollout verification checks the native controller results.
