# Muse INT4 on one RTX 3090

This trial keeps three slots in one shared 262,144-token Q8_0 cache. The CPU runs the vision projector.
The same server exposes `muse-glimmer-1.5-30b-uncensored` to existing clients. A rollout interrupts all clients.

The [manifest](manifest-patch.yaml) pins a [single bundle](https://huggingface.co/exploitnet/Muse-Glimmer-1.5-30B-Uncensored-RTX3090-GGUF/tree/feec7382be5abbc8aedd0bce0df6c72074f09441).
Its hashes match [Meta's INT4 target, projector and DFlash 2 assistant](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-GGUF/tree/916bf4e6737f6e99751310a7d4c569f21da516aa)
and [AtomicChat's adapter](https://huggingface.co/AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF/tree/be02fed9b4b2145d47068a2589e4cfcfef374b56).
The target uses the adapter once. The previous Q4_K_M checkpoint already includes the edit.

## Rollout checks

Allow 19,243,172,192 additional bytes on each of the NAS and NVMe volumes.
Check the download and cache-sync jobs in Argo CD before judging server startup.
Check server logs for the adapter, draft model, three slots and GPU allocation.
Check logs for 262,144 tokens and three slots. Keep `--fit off` so automatic fitting cannot reduce the context.
Watch DCGM free GPU memory during long prefill and three simultaneous requests. Check pod restarts and CUDA allocation errors.
Confirm positive draft and acceptance counts during text generation. A ready pod alone cannot confirm speculation.

Repeat the [baseline tests](../../../../../benchmarks/ai-realworld-load/baselines/2026-12-24-muse-15-single-3090-llamacpp/README.md).
Check all four effort levels, image questions, tool arguments, long retrieval and three concurrent clients.
Compare time to the final answer at equal effort. The assistant proposes up to seven tokens per step and the target verifies them.

If loading fails, speculation stays inactive or checks regress, restore only `models/muse-atomic-q4-llamacpp` in the [picker](../../kustomization.yaml) through a PR.
