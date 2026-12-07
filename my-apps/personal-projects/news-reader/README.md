# News Reader LLM routing

The `news-digest` Temporal worker sends both article summaries and digest titles
to vLLM directly using `LLM_URL`. vLLM has no auth; the image still reads
`LITELLM_API_KEY`, so it gets the placeholder `no-key`. The web UI and
RSS/Reddit fetches do not call the LLM.

`kustomizeconfig.yaml` tells Kustomize how to rewrite generated ConfigMap
references inside `WorkerDeployment`, should the worker mount one again.
The installed controller computes its build ID from the image prefix **and the
full pod template hash**, so any environment or volume change creates a new
worker version without changing the application image.

After ArgoCD sync, check that an article-summary or digest-title workflow
completes with LLM output. Do not infer success from the `WorkerDeployment`
manifest alone.
