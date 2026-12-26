# Presenton

Presentation generation and Mem0 call Bifrost (`http://bifrost.bifrost.svc.cluster.local:8080/v1`) using `muse-glimmer-1.5-30b-uncensored`.
Bifrost has no auth, so the key fields hold the placeholder `no-key`. CPU embeddings
and Pexels image search keep their existing configuration. Presenton sends no
output cap of its own; the backend applies its 16,384-token default.

The pinned application saves provider settings in SQLite's `provider_settings`
row and mirrors them to `/app_data/userConfig.json`. Environment variables alone
cannot override that state. The `reconcile-llm` init container updates only the
four managed LLM fields before startup. It keeps authentication and unrelated
preferences. It also updates the file's recovery copy and sets permissions to
0600. `CAN_CHANGE_KEYS=false` keeps the provider controlled by GitOps.

The existing RWO volume and Recreate strategy make reconciliation run after
the prior process stops. On a fresh volume the script seeds the compatibility
file; upstream migrations create the database. Invalid saved JSON fails startup
instead of discarding configuration. A Git revert must also declare the desired
saved provider settings. Reverting environment variables alone is not enough.

To validate, run `python3 my-apps/ai/presenton/scripts/test_reconcile_llm.py` from the
repository root. After rollout, verify a presentation and its Mem0 calls using the
[AI observability runbook](../../../docs/domains/ai-gpu/ai-observability.md).
