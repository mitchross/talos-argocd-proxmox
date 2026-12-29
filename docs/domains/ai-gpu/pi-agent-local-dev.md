# Pi and Hermes, and which agent to use

This page helps you choose between the two AI agents in this homelab, then sets up Pi on a workstation.
Use Pi when you sit at your keyboard. Use Hermes when the work must run without you.
Pi runs on your PC. Hermes runs in the cluster. Both can use the local GPU model.
If the model side is unfamiliar, read the [Local AI starter kit](index.md) first.

![You run Pi in a terminal. It works on the local checkout and prepares a pull request for review.](../../assets/figures/pi.svg)
![Hermes takes chat or scheduled tasks and runs coding tools in the pod. You review and merge the pull request.](../../assets/figures/hermes.svg)

!!! tip "Do this first"
    1. Pick the agent from the table below.
    2. For Pi, follow [Pi in five minutes](#pi-in-five-minutes). About 5 minutes.
    3. For Hermes, follow [Connect](hermes.md#connect) in the Hermes page.

## Choose an agent

An agent is an LLM that can also run tools: read files, run commands, edit code.
Both agents call **Bifrost** (`https://bifrost.vanillax.me/v1` on LAN, `http://bifrost.bifrost.svc.cluster.local:8080/v1` in-cluster), which routes to the RTX 3090 `llama-server`. LiteLLM is archived.

| Question | Pi | Hermes |
|---|---|---|
| Where does it run? | your PC, in a terminal | one pod in the cluster, all day |
| How do you talk to it? | `pi` in a terminal | `https://hermes.vanillax.me` (Tailscale) |
| What is it good for? | coding in a repo on your PC | cluster health checks, daily digest, chat, opening PRs while you are away |
| Which model is its brain? | local Muse Glimmer 1.5 (served as `muse-glimmer-1.5-30b-uncensored`); `pi-direct-openrouter` is the explicit cloud opt-in | Claude Opus, with `muse-glimmer-1.5-30b-uncensored` in the picker as a no-cost choice |
| Who writes code? | Pi itself, with the brain model | Codex or Claude Code inside the pod |
| Where is its config? | `~/.pi/agent/`, written by chezmoi from `mitchross/dotfiles` | [`my-apps/ai/hermes/config/config.yaml`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/config/config.yaml) |
| Which URL? | `https://bifrost.vanillax.me/v1`, no key | `http://bifrost.bifrost.svc.cluster.local:8080/v1`, no key |
| Can it reach the cluster? | only what your PC can reach | `kubectl` in the pod reads the cluster and does day-to-day fixes. It cannot read Secrets through the API |
| How do you change it? | dotfiles PR, then `chezmoi apply` | PR to `my-apps/ai/hermes/`, then Argo CD rolls the pod |

```mermaid
flowchart LR
    PC[Pi on your PC] -->|https://bifrost.vanillax.me| BF[Bifrost gateway]
    PC -.->|pi-direct-openrouter, explicit opt-in only| OR[OpenRouter, paid]
    Hermes[Hermes pod] -->|bifrost.bifrost.svc:8080| BF
    BF --> LLM[llama.cpp on one 3090, free]
    Hermes -->|brain| Anthropic[Claude subscription]
```

[Hermes in the cluster](hermes.md) owns login, models, coding agents and troubleshooting for Hermes.
The rest of this page sets up Pi on a workstation.

## Pi in five minutes

1. Install Pi: `npm install -g @earendil-works/pi-coding-agent`.
2. Run `chezmoi apply`. It writes `models.json`, `settings.json`, the launchers and the sampler hook.
3. Run `source ~/.zshrc`.
4. Run `pi-qwen-only` in a repo and ask "what does this repo do?".

It worked when Pi answers and Grafana `/d/vllm-inference` shows generated tokens in the llama.cpp row.

## Credentials

The model server takes no key, so the local route needs no credential.
Only `pi-direct-openrouter` needs one. Create it once, outside chezmoi:

```bash
(umask 077; op read 'op://homelab-prod/open-router/api-key-open-router' > ~/.pi/agent/openrouter-api-key)
```

`apiKey` in Pi takes a literal, `$NAME` or `${NAME}` for an environment variable, or `!command`.
Never put a real key in `models.json` as a literal.

## The two launchers

A launcher is a shell alias that starts Pi with one model and one thinking level.
chezmoi writes both into `~/.zshrc`:

```bash
# Provider name is load-bearing: scripts/pi/qwen-sampling.ts only fires on
# vanillax-vllm, so a renamed provider silently drops Qwen's sampler.
alias pi-qwen-only='pi --model vanillax-vllm/muse-glimmer-1.5-30b-uncensored --thinking xhigh --models vanillax-vllm/muse-glimmer-1.5-30b-uncensored'
alias pi-direct-openrouter='pi --model vanillax-direct-openrouter/~deepseek/deepseek-flash-latest --thinking high --models vanillax-direct-openrouter/~deepseek/deepseek-flash-latest'
```

| Launcher | Model | Use it for |
|---|---|---|
| `pi` / `pi-qwen-only` | the local model, xhigh | everyday work; nothing leaves the LAN |
| `pi-direct-openrouter` | DeepSeek Flash via OpenRouter | explicit cloud opt-in, or the model server is down |

Nothing falls back to the cloud: when the model server is busy or down, the request waits or fails.
Only `pi-direct-openrouter` leaves the LAN, and OpenRouter bills it.

## Reasoning defaults

Pi defaults to `xhigh` on the local model. Pick a lower level per session when you want less.
Higher effort uses more time and more output tokens. It does not promise better answers.

The local model is Muse Glimmer 1.5. It accepts only `low`, `medium`, `high` and `xhigh` in `chat_template_kwargs.reasoning_effort`.
`off` and `none` return HTTP 500. The sampler hook maps Pi's levels, see [Local profile](#local-profile).

A resumed session keeps its saved thinking level.
Start a new session with `/new` after you change defaults.

## Tools Pi can use

Pi ships `read`, `bash`, `edit` and `write`. Packages add more:

| Package | Adds |
|---|---|
| `@narumitw/pi-subagents` | background subagent jobs that message the main agent |
| `@dreki-gg/pi-lsp` | LSP diagnostics, hover, definitions, references, symbols |
| `pi-web-access` | web search, URL fetch, GitHub clone, PDF extraction |
| `pi-mcp-adapter` | MCP servers as Pi tools; the built-in MCP is off (`"-builtin:mcp"`) |
| `@narumitw/pi-chrome-devtools` | Chrome DevTools Protocol tools |
| `@d3ara1n/pi-ask-user` | an ask-user tool that keeps the transcript visible |
| `@narumitw/pi-goal` | `/goal`: work one objective on its own until done |
| `pi-plan` | plan mode: read-only exploration, then execute |
| `@narumitw/pi-statusline` | replaces the footer with a detailed status line |

chezmoi adds these to `settings.json`. To add one by hand, run `pi install npm:<package>`.
Every tool call runs on the workstation. Only the model request goes to the cluster.

## Subagents

Children inherit the parent's model, so under `pi-qwen-only` they run on the local model.

## Images

The sampler hook sends only the newest image to the local route and replaces older ones with a text marker.
To compare two images at once, use `pi-direct-openrouter`.

## The sampler hook

The sampler hook is the Pi extension `~/.pi/agent/extensions/qwen-sampling.ts`.
Its source is [`scripts/pi/qwen-sampling.ts`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/scripts/pi/qwen-sampling.ts) in this repo.
It runs only for the `vanillax-vllm` provider and these model IDs: `muse-glimmer-1.5-30b-uncensored`, and the old `inkling-2-mini`, `inkling-2-mini-local`, `qwen3.8-27b` and `qwen3.8-27b-local` names that the server still accepts.
It does two things:

1. It keeps only the newest image.
2. It applies the local profile.

### Local profile

The hook sends Qwen4's `generation_config.json` sampler on every local request:
`temperature: 1.0`, `top_p: 0.95`, `top_k: 20`, `min_p: 0.0`, and zero penalties so a stale value cannot stick.
It moves Pi's thinking level to `chat_template_kwargs.reasoning_effort`:

| Pi level | Effort sent |
|---|---|
| off, minimal, low | low |
| medium | medium |
| high | high |
| xhigh, max | xhigh |
| none sent | server default |

It drops `enable_thinking` and `preserve_thinking`, which the local model does not need.

### Keep the sampler current

The hook is a chezmoi external with a 1-hour refresh. To refresh now and compare:

```bash
chezmoi --refresh-externals apply ~/.pi/agent/extensions/qwen-sampling.ts
command diff -u ~/.pi/agent/extensions/qwen-sampling.ts \
        ~/programming/talos-argocd-proxmox/scripts/pi/qwen-sampling.ts
```

No output from `diff` means the copy is current. Running Pi sessions need `/reload`.

## Direct OpenRouter

`pi-direct-openrouter` calls DeepSeek Flash with a workstation key, high reasoning and a 32K output cap.
It bypasses the cluster, and OpenRouter bills it.
The provider definition is in
[`scripts/pi/direct-openrouter.json`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/scripts/pi/direct-openrouter.json).
The sampler hook leaves these requests untouched on purpose.

## Verify

```bash
pi --version
pi --list-models qwen4
type pi-qwen-only; type pi-direct-openrouter
```

Expect these values:

| Model | Context | Output |
|---|---|---|
| `muse-glimmer-1.5-30b-uncensored` (Muse Glimmer 1.5) | 262,144 | 48K |
| DeepSeek Flash | roughly 1M | the deliberate 32K Pi cap |

Check the outgoing request kwargs, not the answer length.
The local route sends `chat_template_kwargs.reasoning_effort=xhigh` by default.
Repeat the check with high, low and off. Off must send low.
The [vLLM acceptance matrix](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/vllm/README.md#check-it-works)
covers tools, images and multi-turn history.
A run that exhausts its output budget is inconclusive.

## Reduce reasoning

To reduce reasoning for one session, select a lower level in Pi or launch:

```bash
pi --model vanillax-vllm/muse-glimmer-1.5-30b-uncensored --thinking low --models vanillax-vllm/muse-glimmer-1.5-30b-uncensored
```

To lower the default permanently, change `dot_pi/agent/modify_settings.json` and the alias in dotfiles through a PR.
Run `chezmoi apply`, then start a fresh session.
Do not change model weights, sampler or KV precision to reduce effort.

## CachyOS workstation inventory

This table shows where each part of the Pi setup lives on the workstation.

| Item | State |
|---|---|
| OS | CachyOS rolling release, Arch-based |
| Pi | npm package under `mise`'s Node LTS |
| Launchers | interactive zsh aliases in `~/.zshrc`, from dotfiles `dot_zshrc.tmpl` |
| Providers | `~/.pi/agent/models.json`, from dotfiles `dot_pi/agent/modify_private_models.json` |
| Defaults, Ctrl+P scope | `~/.pi/agent/settings.json`, from dotfiles `dot_pi/agent/modify_settings.json` |
| Request hook | `~/.pi/agent/extensions/qwen-sampling.ts`, a chezmoi external from this repo |
| Packages | listed under `packages` in `~/.pi/agent/settings.json` |

## Reference: `~/.pi/agent/models.json`

chezmoi writes the `vanillax-vllm` provider below and adds the
[direct OpenRouter provider](https://github.com/mitchross/talos-argocd-proxmox/blob/main/scripts/pi/direct-openrouter.json).
CI checks this block against the vLLM Deployment, so keep it the same as the dotfiles copy.

```json
{
  "providers": {
    "vanillax-vllm": {
      "baseUrl": "https://bifrost.vanillax.me/v1",
      "api": "openai-completions",
      "apiKey": "not-needed",
      "compat": {
        "supportsDeveloperRole": false,
        "supportsReasoningEffort": false,
        "supportsUsageInStreaming": true,
        "maxTokensField": "max_tokens",
        "thinkingFormat": "chat-template",
        "chatTemplateKwargs": {
          "enable_thinking": {
            "$var": "thinking.enabled"
          },
          "reasoning_effort": {
            "$var": "thinking.effort",
            "omitWhenOff": true
          },
          "preserve_thinking": {
            "$var": "thinking.enabled"
          }
        }
      },
      "models": [
        {
          "id": "muse-glimmer-1.5-30b-uncensored",
          "name": "Muse Glimmer 1.5 30B (llama.cpp, LAN, 262K, vision)",
          "reasoning": true,
          "thinkingLevelMap": {
            "off": "low",
            "minimal": null,
            "low": "low",
            "medium": "medium",
            "high": null,
            "xhigh": "xhigh",
            "max": null
          },
          "input": ["text", "image"],
          "contextWindow": 262144,
          "maxTokens": 49152,
          "cost": {
            "input": 0,
            "output": 0,
            "cacheRead": 0,
            "cacheWrite": 0
          }
        }
      ]
    }
  }
}
```

Do not rename the provider or the model ID.
The sampler hook runs only for the `vanillax-vllm` provider name.

## Reference: `~/.pi/agent/settings.json`

This file sets the defaults and the Ctrl+P scope.
chezmoi merges these keys and leaves machine-local keys, such as `theme`, alone.
CI checks `defaultThinkingLevel` and the per-model thinking levels, so keep this block the same as the dotfiles copy.

```json
{
  "defaultProvider": "vanillax-vllm",
  "defaultModel": "muse-glimmer-1.5-30b-uncensored",
  "defaultThinkingLevel": "xhigh",
  "modelThinkingLevels": {
    "vanillax-vllm/muse-glimmer-1.5-30b-uncensored": "xhigh",
    "vanillax-direct-openrouter/~deepseek/deepseek-flash-latest": "high"
  },
  "enabledModels": [
    "vanillax-vllm/muse-glimmer-1.5-30b-uncensored"
  ],
  "compaction": {
    "enabled": true,
    "reserveTokens": 49152,
    "keepRecentTokens": 20000
  }
}
```

`compaction.reserveTokens` holds back 49,152 tokens, so a long session compacts before it overflows.
