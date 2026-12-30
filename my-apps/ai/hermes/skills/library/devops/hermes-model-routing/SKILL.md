---
name: hermes-model-routing
description: Route Hermes subagents and helper calls to cheaper models.
version: 0.1.0
author: Hermes
metadata:
  hermes:
    tags: [Hermes, Delegation, Model Routing, Fallback, GitOps]
---

# Hermes Model Routing

Sets up per-subagent model routes (the official `advanced-delegation` plugin), helper-task (auxiliary) models, and a provider fallback chain for the Git-managed Hermes pod. Everything ships as one PR to talos-argocd-proxmox. It does not change the main chat model, and it never edits the live `config.yaml`, because the next pod start overwrites it.

## When to Use
- "Set up the model routing / delegation from that video."
- "Use my Codex, Claude, Qwen and local models."
- "Am I burning Opus? Is the work actually delegating?": run `scripts/usage_split.py` before you propose changes.
- "Move Hermes to the new Opus." / "Replace the local model.": see the two sections after the procedure.
- "Stop burning my Claude limits." / "Fall back to Codex when Claude rate-limits."
- "Move compression, titles or Kanban jobs to a cheap model."

## Prerequisites
- Hermes 0.22.5 or newer (`/opt/hermes/bin/hermes --version`). The plugin refuses older cores.
- Repo rules from the `homelab-gitops-change-prs` skill: worktree, feature branch, PR, never merge.
- Provider logins already on the volume: `hermes auth list` shows `anthropic`, `openai-codex`, `copilot`, `custom:homelab-vllm`.

## How to Run
Invoke every command through the `terminal` tool. Edit the worktree copy of `my-apps/ai/hermes/config/config.yaml` with `patch`. Validate with `scripts/validate_routes.py`.

## Quick Reference
- Model ids per provider: `/opt/data/provider_models_cache.json`. Local list: `GET http://bifrost.bifrost.svc.cluster.local:8080/v1/models` (Bifrost routes `llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored` and bare `muse-glimmer-1.5-30b-uncensored` to `llamacpp-server`).
- Install the plugin: `hermes plugins install advanced-delegation`. It lands in `/opt/data/plugins/advanced-delegation`. Pin a commit with `--ref <40-char-sha>`. Run non-interactively with `--enable --yes-deps`.
- Route block: `delegation.backend: model_map`, `delegation.backends.model_map.{default, options[]}`. Each option has `name`, `description`, `provider`, `model`, optional `reasoning_effort`, `service_tier` and `fallback_providers`.
- Chat fallback: top-level `fallback_providers: [{provider, model}]` plus `fallback.min_switch_reset_seconds`.
- Helper tasks: `auxiliary.<task>.{provider, model}`. Tasks include `title_generation`, `skills_hub`, `mcp`, `triage_specifier`, `kanban_decomposer`, `compression`, `approval`, `curator`. Defaults are in `/opt/hermes/hermes_cli/config_defaults.py`.
- Docs: `/docs/plugins/advanced-delegation` and `/docs/user-guide/features/fallback-providers`.

## Procedure
1. Inventory the models. Read the provider cache and vLLM's model list. Mitch's policy is vLLM only for local work: no Hermes route, fallback or helper uses a cloud model through a gateway. LiteLLM is archived; nothing in Hermes routes through it.
2. Install the plugin on the volume so validation can import it: `hermes plugins install advanced-delegation`. It stays inert until the restart.
3. Write the routes in the worktree config. Keep the descriptions to one line, because they are the only thing the agent reads when it picks a route. The current set:
   - `local`: `homelab-vllm` / `muse-glimmer-1.5-30b-uncensored` (vLLM directly, no cloud fallback)
   - `balanced`: `anthropic` / `claude-sonnet-5-6`
   - `codex`: `openai-codex` / `gpt-6.3-astra`
   - `opus`: `anthropic` / `claude-opus-5-6` at `reasoning_effort: medium` (this is the default)
   - `plan`: `anthropic` / `claude-fable-5-2` at `reasoning_effort: high`, planning only
   - `deep`: `anthropic` / `claude-opus-5-6` at `reasoning_effort: high`
   Keep `delegation.provider/model` too, so switching `backend: default` is the rollback.
4. Add the chat fallback chain: `openai-codex/gpt-6.3-astra`, then `anthropic/claude-sonnet-5-6` (no cloud LiteLLM entry), with `min_switch_reset_seconds: 120`. Give the Claude routes a `fallback_providers` entry pointing at Codex.
5. Move the cheap helper tasks to `homelab-vllm/muse-glimmer-1.5-30b-uncensored` with `auxiliary.<task>.extra_body.chat_template_kwargs.reasoning_effort` (`low`; thinking shares `max_tokens`, and Muse 1.5 returns HTTP 500 for `off` and `none`): titles, `skills_hub`, `mcp`, `triage_specifier`, `kanban_decomposer`. `compression` and `background_review` also run on the local model. Keep `approval` on the main model.
6. Add `advanced-delegation` to `plugins.enabled` and to the plugin loop in `scripts/seed.sh`. Update the model-policy line in the Hermes `CLAUDE.md`.
7. Validate: run `scripts/validate_routes.py <worktree config.yaml>`. Every route and fallback must print OK.
8. Commit, push and open the PR. Cite both docs pages in the body. Tell the user to merge between jobs, then open a NEW chat.

## Bump a model family (for example Opus and Sonnet 5.5 to 5.6)
1. Call each new ID through the pod's login first: `claude -p --model <new-id> "Reply OK"`. A provider list does not prove that an ID answers.
2. Find every pin with one `git grep` for the old IDs and display names over `my-apps/ai/hermes` and `docs/domains/ai-gpu`. Pins also sit in `deployment.yaml` (`ANTHROPIC_MODEL`), `config/SOUL.md`, `CLAUDE.md`, `skills/` and `skills/library/`.
3. Replace IDs and names in one pass, then run the same grep again. Check Grafana queries for filters on the old ID, because a filter silently drops the new model's rows.
4. Validate, then ship one PR.
5. After the merge, sync the live copies of changed library skills by hand. The seed never overwrites them.

## Replace the local model
1. List direct vLLM callers, app defaults, helper tasks, pickers, dashboards and cost definitions, in app code as well as manifests.
2. Prove the new model's request contract before you move callers. Follow [Local reasoning quality](references/local-reasoning-quality.md). Do not copy the old model's sampling or effort settings.
3. Keep the old names as vLLM served names until every client is renamed. A compatibility name must not turn a private route into a cloud route.
4. Test short helpers separately. Thinking can use their whole output budget even when normal chats work.
5. Keep both old and new names in dashboards, so history stays visible.
6. Merge the vLLM change before its consumers, and Hermes last, because its restart kills running agents.

## Pitfalls
- Check `input` in `my-apps/ai/pi-roam/models.json` for each vision model. Pi replaces user and tool images with text when `image` is missing.
- Routes cover `delegate_task` only. Kanban workers run the profile's main model unless the card sets `--provider openai-codex --model gpt-6.3-astra`. The skill or prompt picks between `claude -p` and `codex exec`. Count all of them before you say where the work goes.
- When the user asks "is the work delegating?", answer about subagents, Kanban, hand-offs and background review. The main chat stays on Opus on purpose.
- The parent rarely picks a cheap route on its own (about 1 subagent in 60 when `balanced` was the default). To shift work, change `default` or put concrete task types in the route descriptions.
- Long chats replay their whole history on every call, so measure input tokens per main-loop call before you tune routes. `compression.threshold_tokens` caps the history. A lower cap compacts earlier and can lose detail.
- Do not set an explicit `auxiliary.vision` backend. It forces text mode for every model, so Opus and Sonnet lose native images (`agent/image_routing.py`). Set `supports_vision: true` on the model under `providers.<name>.models` instead.
- A CLI chat with a scratch `HERMES_HOME` can fail in the pod with `profile_mismatch`. Check config offline with `scripts/validate_routes.py`.
- A missing plugin fails closed. If `backend: model_map` is set while the plugin directory is missing, every `delegate_task` call is refused ("No subagent was started"). Hermes itself still runs.
- `seed.sh` runs under `set -eu`, and its plugin install has no `|| echo` fallback. If GitHub is unreachable on a fresh volume, the init container fails and Hermes never starts.
- Codex credentials can't be reconstructed. `openai-codex` lives only in `$HERMES_HOME/auth.json` and has no env-var path. On a fresh volume the `codex` route and the Codex fallback fail until someone runs `hermes auth add openai-codex`.
- One-shot runs (`hermes chat -q`) cap delegation at 2 subagents (`delegation.oneshot_max_children`). Test the routes two at a time. Each result names its route in `route.label` (there is no `option` field), plus `provider` and `model`.
- Routes are built at session start. Chats already open keep the old schema, and the merge restarts the pod and kills running agents.
- Routing doesn't save main-chat quota: the main chat stays on Opus. Say so when the user expects "no more limits". The fallback chain is what actually stretches them.
- Users ask "why can't it auto-select?" It does: the parent picks a route for each subagent. `default` only applies to tasks that pick none.
- `api_key:` on a route is stored in plain text. Use `provider:` so credentials stay in env or `auth.json`.
- The validator checks credentials against whatever `HERMES_HOME` is exported. Run it with `HERMES_HOME=/opt/data` for the live check, or with an empty scratch home to see what breaks on a fresh volume. With an empty home, the `homelab-vllm` routes show "Unknown provider" because that home has no `providers:` block, and `openai-codex` shows "no Codex OAuth token". Subagents can leave `HERMES_HOME` pointing at a scratch dir in the shared terminal, so check `echo $HERMES_HOME` before you trust a failure.
- To see the real model split, run `python3 scripts/usage_split.py [days]` first. Don't use vLLM metrics alone: they carry no caller, and Anthropic and Codex calls never reach vLLM. Hermes's own records cover the rest: `hermes insights --days N`, the dashboard Analytics tab, `state.db` table `session_model_usage` (model, billing_provider, task = '' for the main loop, joined to `sessions.source` for desktop/kanban/subagent/cron), and the Grafana board `/d/hermes-ai-split` fed by the `usage-exporter` sidecar. Relay shared metrics only upload to Nous; the catalog `hermes_otel` plugin is the OTLP route but sends full prompts unless `content_capture: off`.
- For a source video, transcribe it with the `video-transcribe` skill. Hand the user a timestamped summary, not the full verbatim transcript.

## Verification
Invoke through the `terminal` tool: `HERMES_HOME=/opt/data /opt/hermes/.venv/bin/python scripts/validate_routes.py <worktree>/my-apps/ai/hermes/config/config.yaml`. It should print OK for every route and fallback. After the merge and restart, run one `delegate_task` per route and check that each result's `route` field names the expected provider and model.
