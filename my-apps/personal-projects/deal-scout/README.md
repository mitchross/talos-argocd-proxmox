# Deal Scout LLM routing

The dashboard's `DIGEST_LLM_URL` targets vLLM directly. vLLM has no auth, but
the image skips the LLM when `LITELLM_API_KEY` is empty, so it is set to the
placeholder `no-key`. The Temporal scanner worker does not call the LLM.

Authentication used to be a source-patching init container here, because the
pinned image had no setting for it. Deal Scout supports the key natively from
v0.13.0, so the overlay is gone. Do not reintroduce it.

Without a key the digest renders a facts-only summary, so after an
ArgoCD sync generate a dashboard digest and confirm it contains LLM prose.
Rendering alone does not prove a successful inference.
