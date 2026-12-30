# Hermes in the cluster

Hermes runs in a Talos pod. Use this guide to connect, check a task or fix a deployment.
Argo CD syncs [the Hermes directory](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/ai/hermes) as `my-apps-hermes`.

![You run Pi in a terminal. It works on the local checkout and prepares a pull request for review.](../../assets/figures/pi.svg)
![Hermes takes chat or scheduled tasks and runs coding tools in the pod. You review and merge the pull request.](../../assets/figures/hermes.svg)

[Connect](#connect) · [Check a task](#runtime-limits-and-task-recovery) · [Recover skills](#skill-recovery) · [Troubleshoot](#troubleshooting)

<details markdown="1">
<summary>Install Hermes or set up a workflow</summary>

[Compare Pi and Hermes](pi-agent-local-dev.md) · [Install on a PC](hermes-one-computer.md) · [Install on another cluster](hermes-other-clusters.md)

[Daily workflows](hermes-how-i-work.md) · [Home repo and shared skills](home-repo.md) · [Which repo owns a change](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/CLAUDE.md)

</details>

!!! tip "Do this first"
    1. Turn on Tailscale if you are away from home.
    2. Open `https://hermes.vanillax.me` and sign in ([Connect](#connect)).
    3. In Chat, ask "Which apps are unhealthy? Show the read-only checks and their results."

## What Hermes is

An agent combines a language model with tools that can run commands or edit files.
Hermes is an agent that keeps running when nobody is at a keyboard.
One pod in the `hermes` namespace runs a gateway for cron jobs and chat platforms, plus a web dashboard.
Hermes remembers across sessions through Hindsight, the memory service in this cluster, and loads skills on demand.

Hermes can inspect the cluster. Ask it for evidence before approving a restart, a replica change or a node cordon.
For a code or config change, it runs Claude Code, Codex, or Antigravity CLI (`agy`) inside its own pod to open a pull request, routes diffs through the read-only `codex-reviewer` profile, and delegates native macOS/iOS or local workstation builds to Tier 2 LAN peer spokes (`mac` and `cachy`).
You merge the pull request, and Argo CD deploys it.

<details markdown="1">
<summary>See the gateway, storage, models and workstation connections</summary>

```mermaid
flowchart LR
    accTitle: How Hermes connects to other tools
    accDescr: The cluster runs the default Hermes profile. It sends work to coding agents, local models and desktop peers.
    subgraph Clients["Thin Clients (1 URL: hermes.vanillax.me)"]
        CachyUI["CachyOS Hermes Desktop"]
        MacUI["Mac Hermes Desktop"]
        Conduit["Conduit Mobile (Tailscale VPN)"]
    end

    subgraph Cluster["Talos K8s Cluster (Argo CD)"]
        GW["gateway-internal-technitium"] --> Dash["Hermes Dashboard :9119"]
        Dash --> Hub["Default Hermes (Opus 5.6)\nclaude -p · codex exec · agy -p\nFable 5.2 plan · local compaction/aux"]
        Hub <--> Rev["Codex Reviewer Profile\ngpt-6.3-astra · read-only\nponytail-review"]
        QLab["Qwen Lab (5 profiles)\nLocal Muse via Bifrost"]
        HS[("Hindsight DB (PG 19)\nbank: hermes · 6h kopiur\nLocal model extraction")]
        VLLM["llama-server (1x 3090 · 3 slots)\nMuse 1.5 as muse-glimmer-1.5-30b-uncensored (262K)"]
        Vol[("hermes-data PVC · 6h kopiur")]
    end

    subgraph Peers["Tier 2 LAN Peer Spokes (:8642 · muse-glimmer-1.5-30b-uncensored + local LLM)"]
        MacPeer["Mac Peer (192.168.100.100:8642)\nXcode · Expo iOS · Simulator\nBlocks ~/programming/work"]
        CachyPeer["CachyOS Peer (192.168.10.186:8642)\nROCm · Linux · Android\nBlocks ~/programming/work"]
    end

    CachyUI & MacUI & Conduit --> GW
    Hub <--> HS
    Hub & HS & QLab --> VLLM
    Hub --> Vol
    Hub <-->|"Cilium :8642 + Bearer key"| MacPeer & CachyPeer
    MacPeer & CachyPeer -.->|"bifrost.vanillax.me (free)"| VLLM
```

</details>

## Connect

Hermes has no public address. Away from home, turn on Tailscale first.
The Tailscale app on TrueNAS (`192.168.10.133`) must provide two things:

| Tailscale setting | Value | Without it |
|---|---|---|
| Approved subnet route | `192.168.10.0/24` | The client cannot reach the gateway |
| Split DNS for `vanillax.me` | `192.168.10.15` (Technitium) | `hermes.vanillax.me` does not resolve |

1. Open `https://hermes.vanillax.me`.
2. Sign in with username `vanillax` and the password from the `hermes` item in the 1Password vault `homelab-prod`.
3. Open the Status page to see the gateway. Open the Chat tab to start a session.

It worked when the Status page shows the gateway as running.

## Choose the chat model { #pick-the-brain }

The chat model answers your messages and decides which tools to use.
The model picker sits at the bottom right of the chat box.
Click "Refresh models" once after a new login.

New sessions, the daily digest and Kanban workers on the default profile start on Claude Opus 5.6 (`claude-opus-5-6`) at medium effort, under the Anthropic provider.
The `homelab-vllm` provider lists `muse-glimmer-1.5-30b-uncensored`, which runs on the cluster RTX 3090 without a provider fee.
That name currently serves Muse Glimmer 1.5 30B ([model catalog](model-catalog.md)).
It never falls back to a cloud model; when the server is down, it fails.
GitHub Copilot comes from the `gh` login.
The choice holds for that session.

When Claude rate-limits or returns an error, the chat moves to Codex (`gpt-6.3-astra`), then to Claude Sonnet 5.6.
Hermes waits instead of switching when the limit resets within 2 minutes.

The chat model coordinates the task. Other models do the delegated work:

| Work | Model | Set in |
|---|---|---|
| Subagents (`delegate_task`) | Route `opus` (Opus 5.6, medium) by default. `plan` (Fable 5.2) writes plans. `codex` takes exploratory work and second opinions. Hermes scales the rest up to `deep` (Opus high) or down to `balanced` (Sonnet) or `local` (the cluster model). It states each pick in one line before it starts | `config/config.yaml`, `delegation`; `config/SOUL.md` |
| Code changes | A Fable 5.2 planning pass for multi-step changes, then Claude Code on Opus 5.6 at high effort. Sonnet 5.6 for spelled-out fixes. Codex `gpt-6.3-astra` for exploratory spikes and rate-limit backup, plus `agy -p` as a Gemini-family third backend. Inside a run, Claude Code picks each of its own subagents' models and prints the pick | `skills/homelab-ops/SKILL.md`, `config/agent-rules.md` |
| Second-model PR review | Dedicated read-only `codex-reviewer` profile (`openai-codex/gpt-6.3-astra`, low effort, fresh context, `ponytail-review`) | `codex-reviewer/`, `scripts/seed-codex-reviewer.py` |
| Compaction and internal helpers | `muse-glimmer-1.5-30b-uncensored` on the cluster GPU (`low` via `chat_template_kwargs`; Muse 1.5 rejects `off`), including `compression`, `background_review`, `session_search`, `memory_query_rewrite`, `curator`, `profile_describer`, `group_router`, and titles; `approval` stays on the main model | `config/config.yaml`, `auxiliary` |
| Native Mac / CachyOS builds | Tier 2 LAN peer spokes (`mac` at `192.168.100.100:8642`, `cachy` at `192.168.10.186:8642`), configured via `dotfiles` (chezmoi) on `homelab-vllm` (`muse-glimmer-1.5-30b-uncensored`) | `config/config.yaml` (`bot_peers`), `peers-egress.yaml` |

Kanban workers run the profile's main model (Opus) unless the card names another one.
To send a card to Codex, create it with `--provider openai-codex --model gpt-6.3-astra`.

## Log the coding agents in once

Claude Code needs no login, because its token comes from 1Password.
Codex and `gh` keep their logins on the volume.
Do each login once from the dashboard terminal (bottom bar, terminal icon):

1. Open chatgpt.com, go to Settings, then Security and login, and turn on device code sign-in.
2. Log in to Codex. Open the link, sign in with the ChatGPT account, and enter the code:

    ```bash
    codex login --device-auth
    ```

3. Log in to GitHub. Pick GitHub.com and follow the device code:

    ```bash
    gh auth login --web --git-protocol https
    gh auth setup-git
    ```

4. Log in to Antigravity CLI (`agy`). Launch `agy` once in the dashboard terminal, open the printed Google sign-in URL in your browser, and paste the auth code back. State stays in `/opt/data/.gemini` (symlinked into `/opt/data/home/.gemini`).

It worked when `codex login status`, `gh auth status`, and `agy --version` all succeed.

Then ask Hermes in a chat: "run `command -v claude codex agy; gh auth status; codex login status; agy --version` in the terminal".
Hermes's terminal uses its own home directory, `/opt/data/home`, and the seed links the logins into it.
This chat check proves that Hermes itself can see the logins.

The seed runs `gh auth setup-git` again on every start.
A restored volume keeps the Codex and GitHub logins.

### Hosted logins

A script checks five logins every 15 minutes without sending a prompt.
The usage exporter publishes `hermes_login_ok`. Alertmanager groups warnings for the Hermes Kanban monitor.
`HermesLoginRequired` identifies the affected login. `HermesLoginCheckMissing` means a check failed or went stale.
The checks detect local sign-outs and reported authentication failures. A provider can revoke a credential before its CLI detects it.

Run the matching command in the hosted Hermes terminal. Keep browser codes and tokens private.

| Provider label | Renewal |
|---|---|
| `codex` | `codex login --device-auth` |
| `hermes-codex` | Try `hermes auth refresh openai-codex`. If it fails, run `hermes auth add openai-codex --type oauth`. |
| `claude`, `hermes-claude` | Run `claude setup-token`. Update `homelab-prod/claude-code/oauth_token` in 1Password. Wait for External Secrets to sync, then restart Hermes through Argo CD. |
| `antigravity` | `agy login --no-browser` |

To reach the hosted terminal from a workstation, run:

```sh
kubectl -n hermes exec -it deploy/hermes -c hermes -- /command/s6-setuidgid hermes env HOME=/opt/data bash
```

[Hindsight's optional Luna login](model-catalog.md#opt-in-to-luna-for-hindsight-extraction) lives in a separate pod.

## Ask about the cluster

In the Chat tab, ask in plain words: "is the cluster healthy", "why is wyze-bridge degraded", "which backups failed this week".
Hermes loads the `homelab-ops` skill and runs the read-only `kubectl` checks.
It names the Git directory that owns a fix.
Config changes go through a pull request, because Argo CD reverts any change made directly in the cluster.

The daily digest is under Cron in the dashboard. Click the Trigger button to run it by hand.

To ask for a fix, write something like "open a PR that fixes the wyze-bridge secret".
Hermes starts Codex or Claude Code in its pod with the evidence, waits, and reports the pull request link.
You merge, and Argo CD deploys. Hermes never merges into `main` or `master` without your explicit yes.
Hermes may merge a feature branch into another feature or integration branch without asking.
A plan, skill, Kanban card, memory or earlier conversation never authorizes a merge into `main` or `master`, or a production change.

```mermaid
sequenceDiagram
    accTitle: How an iOS change reaches review
    accDescr: Hermes coordinates the coding agent, desktop checks, a second review and the pull request.
    participant Y as You (Mac / CachyOS / Conduit)
    participant H as K8s Hermes Hub
    participant A as Coding Agent (claude / codex / agy)
    participant P as Peer Spoke (mac :8642 / cachy :8642)
    participant R as Codex Reviewer (gpt-6.3-astra)
    participant G as GitHub & Argo CD
    Y->>H: "implement feature X and test on iOS"
    H->>A: branch + implement + unit tests
    A->>G: push feature branch
    H->>P: hermes peer run mac (Xcode / Expo iOS build)
    P-->>H: native build + simulator result
    H->>R: review feature branch diff (read-only)
    R-->>H: APPROVE / REQUEST CHANGES verdict
    H->>G: open PR with verdict & build summary
    Y->>G: review and merge
    G->>G: Argo CD syncs cluster changes
```

Hermes ends each hand-off report with `Agent: …, model: …, effort: …`, copied from the agent's own output.
To check the pinned models by hand, run:

```bash
kubectl -n hermes exec deploy/hermes -c hermes -- /command/s6-setuidgid hermes env HOME=/opt/data claude -p "Reply with exactly: OK" --max-turns 1 --output-format json | jq '.modelUsage | keys'
```

Expected: `["claude-opus-5-6"]`.

```bash
kubectl -n hermes exec deploy/hermes -c hermes -- /command/s6-setuidgid hermes env HOME=/opt/data codex exec --skip-git-repo-check --sandbox read-only "Reply with exactly: OK" 2>&1 | grep -E "^(model|reasoning effort):"
```

Expected: `model: gpt-6.3-astra` and `reasoning effort: low`.

## Add a chat platform

1. Add the bot token to 1Password.
2. Add the secret keys to `externalsecret.yaml` through a pull request.
3. Restart the pod after Argo CD syncs the change.

| Platform | Secret keys |
|---|---|
| Telegram | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USERS` |
| Home Assistant | `HASS_TOKEN` (already wired) |

## Verify

```bash
kubectl -n argocd get application my-apps-hermes
kubectl -n hermes get pod,pvc,externalsecret,httproute
kubectl -n hermes logs deploy/hermes -c seed --tail=3
curl -s https://hermes.vanillax.me/api/status | jq '{version, gateway_state}'
kubectl -n hermes get snapshot
```

Expect `Synced` and `Healthy`, one `3/3 Running` Hermes pod, `hermes-data` `Bound`, both ExternalSecrets `SecretSynced`, and `[seed] done`.
Expect `"gateway_state": "running"` and a kopiur `Snapshot` that reached `Succeeded` within the last six hours.

### Verify the peers and shared skills

Run these in the Hermes dashboard terminal:

```bash
/opt/hermes/bin/hermes peer list
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.10.186:8642/health
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.100.100:8642/health
python3 /opt/data/scripts/home-pull.py
```

Expect `mac` and `cachy` with `[key set]`, `200` from each peer, and `home-pull: ok`. The `linked` count only counts new or repaired links, so a repeat run prints `linked=0`. `ls /opt/data/workspace/home/.agents/skills | wc -l` shows the total (37 today).
To set up a peer, follow the Hermes peer spokes section of the `dotfiles` README.

## Change Hermes

Git is the source of truth. Never edit `config.yaml` or the skill in the pod, because the next start overwrites them.

| Change | Do this |
|---|---|
| Env vars, resources, route, backup | Open a PR to `my-apps/ai/hermes/`. Argo CD rolls the pod. |
| Model, providers, memory, plugins | Open a PR to `config/config.yaml`. The seed copies it over the volume on the next start. |
| The ops skill or the digest | Open a PR to `skills/homelab-ops/SKILL.md`. |
| Tools or agent versions | Open a PR to homelab-images `images/hermes-dev`, wait for the CI image, then open a digest PR here. See [The image](#the-image). |
| Passwords and tokens | Edit 1Password. The ExternalSecret refreshes within 1 hour. Restart the pod when no agent work runs. |

Runtime state stays on the volume: sessions, cron jobs, skills that Hermes writes, memories and provider logins.

## Where each part lives

Paths without a prefix are under `my-apps/ai/hermes/`.

| Piece | Where | Notes |
|---|---|---|
| Image | `ghcr.io/mitchross/hermes-dev` from [homelab-images](https://github.com/mitchross/homelab-images/tree/main/images/hermes-dev), pinned by digest in `deployment.yaml` | Official Hermes plus `claude`, `codex`, `kubectl`, `omnictl`, `talosctl`, `hubble`, `gh`, `tmux`. One container runs the gateway, which serves the Webapp, under s6-overlay |
| Pod | `deployment.yaml` | 1 replica, `Recreate`, starts as root, s6 drops to uid 10000. Init container `seed` runs `scripts/seed.sh` first. Limits are 8 CPU and 16 GiB. The CPU limit caps how many workers Jest and cargo start. VPA sets the requests |
| Sidecars | `deployment.yaml`, `scripts/gc-worktrees.sh`, `scripts/usage-exporter.py` | `worktree-gc` deletes idle build output. `usage-exporter` serves model usage totals on `:9464/metrics` |
| Rust toolchains | `scripts/seed.sh` | `RUSTUP_HOME=/opt/data/tools/rustup` on the volume. The image's toolchain is linked as default `hermes-image`. A repo's `rust-toolchain.toml` version installs once on first use (`RUSTUP_AUTO_INSTALL=1`) |
| Settings | `config/config.yaml` becomes a ConfigMap, and `scripts/seed.sh` copies it to `/opt/data/config.yaml` on every start | Model, providers, memory, Webapp URL, plugins, timezone |
| Plugins | `scripts/seed.sh` | Installs `hindsight`, `homeassistant` and `advanced-delegation` into the volume on first start, plus `conduit_push` (Conduit iOS app) at a pinned commit |
| Coding agents | `scripts/seed.sh`, `skills/homelab-ops/SKILL.md` | The seed clones the talos repo into `/opt/data/workspace`, writes the Hindsight hook configs, and installs the Claude Code and Codex hooks. The skill runs `claude -p` or `codex exec` in the background |
| Brain | `claude-opus-5-6`, medium reasoning effort, through the Claude Code token (`config.yaml`) | Qwen (`providers.homelab-vllm`, local, no cost) and GitHub Copilot (`gh` login) stay selectable per session |
| Coding agents' models | `ANTHROPIC_MODEL=claude-opus-5-6` + `--effort high`; `.codex/config.toml` `gpt-6.3-astra` + `low` | The skill passes the model and the effort on every run and reports both on every hand-off. See [Pick the brain](#pick-the-brain) |
| Claude login | 1Password `claude-code/oauth_token` feeds `CLAUDE_CODE_OAUTH_TOKEN` | From `claude setup-token` on the Max plan. No browser login in the pod |
| Gitea login | 1Password `gitea/git_token` feeds `GITEA_TOKEN` | Git credential helper for `https://gitea.vanillax.me`. Clone and push work. There is no `tea` CLI |
| Dashboard login | 1Password `hermes/dashboard_password` and `dashboard_secret` feed Secret `hermes-secrets` | Username `vanillax`. The secret signs sessions, so logins survive restarts |
| Memory | Hindsight in the cluster, bank `hermes`. Plugin settings are in `config/hindsight-hermes.json`, which the seed copies to `hindsight/config.json` | Key from 1Password `hindsight/tenant_api_key` |
| Home Assistant | 1Password `home-assistant/ha-longlived-token` feeds `HASS_TOKEN` | Turns on the Home Assistant platform and entity tools |
| Route | `httproute.yaml` | `gateway-internal-technitium` only. Remote clients use Tailscale |
| Volume | `pvc.yaml` | `hermes-data`, 200Gi Longhorn, restore-before-bind |
| Scratch volume | `deployment.yaml` (`scratch` volume) | 150Gi generic ephemeral volume on the one-copy `longhorn-scratch` class, mounted at `/opt/scratch`, backup-exempt. Kubernetes creates it with each pod and deletes it with the pod, so it starts empty after every restart and a dead replica node never strands Hermes. Holds caches and Rust intermediates, so backups of `hermes-data` hold only state worth restoring. The `worktree-gc` sidecar deletes Cargo build dirs idle for 12 hours, or for 1 hour once the volume is 85% full |
| Backups | `kopiur/hermes-data.yaml` | Every 6 hours at :28. Keeps 8 hourly, 14 daily, 8 weekly, no monthly. The mover runs as 10000:10000. Longhorn also keeps 6 hourly CSI snapshots on the volume, and they do not survive loss of the volume |
| Trim | Longhorn volume field `spec.unmapMarkSnapChainRemoved: enabled`, set live and not in Git | Lets the daily `fstrim-daily` job (02:45 UTC) free deleted blocks. Without it the hourly snapshots block the trim, the volume grows to its full 200 GiB, and each backup copies all of it. Each trim removes the hourly snapshots. A recreated volume loses the field. Set it again: `kubectl -n longhorn-system patch volumes.longhorn.io <volume> --type merge -p '{"spec":{"unmapMarkSnapChainRemoved":"enabled"}}'` |
| Cluster access | `rbac.yaml`, `config/kube-in-cluster.yaml` | `kubectl` from the image runs as ServiceAccount `hermes`. `hermes-viewer` reads, with no Secrets or ConfigMaps except `kube-system/cilium-config` through `hermes-cilium-config-reader`. `hermes-operator` restarts, deletes and evicts pods, scales, cordons, deletes PVCs, and execs in every namespace. `storage-bench` and `restore-canary` add Roles for the storage benchmark and the restore drill. Exec can read any Secret mounted in a pod. `hermes-cluster-admin` binds the built-in `cluster-admin` role on top, by design, so Hermes can fix anything while Mitch is away |
| Omni and Talos | 1Password `hermes-omni-sa` (`OMNI_ENDPOINT`, `OMNI_SERVICE_ACCOUNT_KEY`) feeds `hermes-secrets`. The seed writes `~/.talos/config` | Omni Operator role, which manages clusters and machines but not users or service accounts |
| Pi SSH | `config/ssh_config`, `config/known_hosts`, `pi-egress.yaml` | `ssh pi` reaches the rpi5 as `vanillax` (Docker, sudo). Files live in `/opt/data/.ssh`, because OpenSSH uses the passwd home, not `$HOME`. The key is never regenerated. Its public half is in the Pi's `authorized_keys` |
| Personality | `config/SOUL.md` is copied to `/opt/data/SOUL.md` on every start | Tone and hard rules. Edit it in Git, never in the pod |
| Coding agent rules | `config/agent-rules.md` is installed as `~/.codex/AGENTS.md` and `~/.claude/CLAUDE.md` on every start | Git, code, comment and writing rules for `codex` and `claude` in the pod. Edit it in Git |
| Shared skills (`home` repo) | `/opt/data/workspace/home/.agents/skills` (`config.yaml` `skills.external_dirs`, `cron/home-pull.py`) | Single source of truth for skills shared with Mac and CachyOS. Loaded read-only by Hermes, symlinked into pod `claude -p`, `codex exec`, and `agy -p`, and fast-forwarded hourly without restarting the pod |
| Registry skills | `skills/snapshot.json` | 6 active official Hermes Hub entries (including `antigravity-cli`). `scripts/seed-skills.py` imports missing skills as uid 10000 |
| Commit-pinned cluster skills | `scripts/external-skills.txt` | Reserved for cluster-only GitHub skill pins (shared pins live in `home/.agents/skills/`) |
| Local and edited skills | `skills/library/<category>/<name>/` | Authored skills, saved local copies and the six modified bundled skills. The seed restores them before the snapshot import, only if missing. Refresh Git through a PR |
| Cloudflare | `config.yaml` `mcp_servers.cloudflare` points at `https://mcp.cloudflare.com/mcp`. 1Password `cloudflared-proxmox/api-token` feeds `CLOUDFLARE_API_TOKEN` | Cloudflare's OAuth login needs a browser in the pod, so Hermes sends an API token instead |
| Ops skill | `skills/homelab-ops/SKILL.md` | Six read-only checks, the digest format, and risk-based rules for Omni, Talos and the Pi. Copied to the volume on every start |
| Placement skill | `skills/hermes-change-placement/SKILL.md` | Tells Hermes which repo owns a change to itself: image, talos Git, 1Password or the volume. Copied to the volume on every start |
| Daily digest | `scripts/seed.sh` | Cron job `homelab-digest` at 08:00 (America/Detroit), skill `homelab-ops`. Output goes under `cron/output/` until a chat platform exists |
| Watch jobs | `cron/jobs.txt`, `cron/*.py`, `scripts/seed.sh` | Four script-only cron jobs. The seed rewrites each script from Git and creates a missing job. It never changes a job that exists |
| Memory audit | `cron/memory-audit.py` (job `memory-audit`, Sunday 23:30 local) | Script-only. It re-queues failed Hindsight consolidations, retries failed saves, refreshes pages that failed, and rebuilds a page from scratch when its last rebuild is 14 days old. It skips paused pages that have no active refresh trigger (`refresh_cron`, `full_refresh_cron`, or `refresh_after_consolidation`). It sets the `hermes-data` trim field again when a rebuilt volume lost it. It reports a volume that holds 20 GiB and 2x more than its files, and a `hermes-data` backup older than 24 hours. It then opens one Kanban card a week: an agent checks the page claims against Git and the cluster and saves `Correction: <topic>` documents |
| Project continuity | `scripts/projects.txt`, `scripts/project-status.py`, `config.yaml` `hooks` | The seed registers each listed project. The hook adds live Kanban and PR status to a chat's first turn. See [Project continuity](#project-continuity) |
| Drift report | `scripts/report-drift.sh` | Runs at the end of the seed. Lists volume content that Git and the image do not install, in `/opt/data/logs/seed-drift.log` |

### Where a change goes

| The change is | Put it in | A rebuild restores it from |
|---|---|---|
| A program (`helm`, `bun`, a CLI) | The `hermes-dev` Dockerfile in homelab-images | The image |
| A setting, a rule, a skill, a cron job or its script | `my-apps/ai/hermes/` | Git, through the seed |
| A secret | 1Password and `externalsecret.yaml` | 1Password |
| State Hermes produces: sessions, Kanban, logins | Nothing to do. It lives on `hermes-data` | The kopiur backup only |

Never install a tool on the volume. Only the backup can restore it, and the drift report lists it on every start.

## The image

The pod runs `ghcr.io/mitchross/hermes-dev`, built in [mitchross/homelab-images](https://github.com/mitchross/homelab-images/tree/main/images/hermes-dev).
The image holds tools only. Everything Hermes writes lives on `hermes-data`.

Nous Research publishes a Docker image but no Helm chart.
The community charts and operators template many agents per cluster.
This cluster runs one agent, so it uses plain Kustomize manifests and its own image.

```mermaid
flowchart LR
    accTitle: How the Hermes image reaches the cluster
    accDescr: The build tests and publishes an image. A pull request pins its digest for Argo CD.
    Df[images/hermes-dev/Dockerfile] --> CI[GitHub Actions build-hermes-dev.yml]
    CI --> Test[scripts/test-hermes.sh] --> GHCR[ghcr.io/mitchross/hermes-dev:main + sha tag]
    GHCR --> PR[Digest PR in this repo] --> Argo[Argo CD] --> Pod[hermes pod]
    Ren[Renovate in homelab-images] --> Df
```

### What the Dockerfile adds

| Layer | Source | Pinned by |
|---|---|---|
| Base | official `nousresearch/hermes-agent` (gateway, dashboard, s6-overlay, Node, Python) | tag + digest |
| `tmux`, `jq`, `less`, `openssh-client`, `build-essential`, `pkg-config`, `libssl-dev`, `protobuf-compiler`, `libprotobuf-dev` | Debian packages | base image |
| `gh` | GitHub CLI `.deb` from the release page | `GH_VERSION` + `GH_SHA256` |
| `kubectl` | `dl.k8s.io` | `KUBECTL_VERSION` + `KUBECTL_SHA256` |
| `omnictl`, `talosctl` | Sidero GitHub releases | `OMNICTL_VERSION` (matches the Omni server), `TALOSCTL_VERSION` (matches the cluster), each with a SHA-256 |
| `hubble` | Cilium GitHub releases | `HUBBLE_VERSION` (near the cluster's Cilium release), SHA-256 checked |
| Claude Code, Codex | npm, installed into `/opt/agents` | `CLAUDE_VERSION`, `CODEX_VERSION` |
| Go, Rust | `go.dev`, `rustup` | `GO_VERSION`, `RUSTUP_VERSION`, `RUST_VERSION` |

`/opt/agents/bin` comes first on `PATH`, so the pinned CLIs win over anything on the volume.
`DISABLE_AUTOUPDATER=1` stops Claude Code from updating itself.
The build runs `hermes-image-smoke` as uid 10000. It fails if `hermes`, `claude`, `codex`, `agy`, `git`, `gh`, `kubectl`, `tmux`, `jq`, `rg`, `node`, `npm`, `python3` or `ssh` is missing.
The image stays root at the end, because s6-overlay needs root to start. It then drops to `hermes` (10000:10000).
Current versions are in the [Dockerfile](https://github.com/mitchross/homelab-images/blob/main/images/hermes-dev/Dockerfile).

### How CI builds it

[`build-hermes-dev.yml`](https://github.com/mitchross/homelab-images/blob/main/.github/workflows/build-hermes-dev.yml) runs on a push or pull request that touches `images/hermes-dev/**`, `scripts/test-hermes.sh`, or the workflow itself, plus manual `workflow_dispatch`.

1. Build for `linux/amd64` only. There is no `arm64` image.
2. Test with [`scripts/test-hermes.sh`](https://github.com/mitchross/homelab-images/blob/main/scripts/test-hermes.sh). The script runs the smoke script as uid 10000 on an empty `/opt/data`, like a fresh PVC. It then boots the container as root and checks that `--version` prints `Hermes Agent v1.x`.
3. Push the tested image as `sha-<commit>-<run>-<attempt>`. On `main` it is also tagged `<hermes-version>` and `main`.
4. Print the digest in the job summary.

Pull requests from forks build and test but push nothing.

### How updates reach the cluster

| Change | Who | Then |
|---|---|---|
| Base image digest, Claude Code, Codex, `gh`, Go, Rust | Renovate in homelab-images opens a PR (weekly routine updates on Monday mornings) | Merge it. CI publishes `<hermes-version>` and `main` |
| `agy` | By hand. Bump `AGY_VERSION`, `AGY_URL`, and `AGY_SHA512` from the Antigravity CLI `linux_amd64.json` manifest | Same |
| `omnictl`, `talosctl`, `kubectl` | Renovate "cluster CLIs" PR (manual approval after cluster upgrade) | Same |
| New digest in this repo | Renovate's `kubernetes` manager watches the pinned `hermes-dev` image in `deployment.yaml` | Merge it. Argo CD restarts the pod |

To pin a digest by hand, read it from the job summary or run:

```bash
docker buildx imagetools inspect ghcr.io/mitchross/hermes-dev:main | grep Digest
```

Put the digest in every `hermes-dev` reference in one PR.
The references are the four containers in `deployment.yaml` (`seed`, `hermes`, `worktree-gc`, `usage-exporter`).
Check with `git grep -n hermes-dev@ my-apps/ai/hermes`.

### Build and test it yourself

From a homelab-images checkout, on an `amd64` machine with Docker:

```bash
docker build --platform linux/amd64 -t hermes-dev:local images/hermes-dev
bash scripts/test-hermes.sh hermes-dev:local
```

It worked when the script prints the tool versions and a `Hermes Agent v0.x` line, and exits 0.

### Check what the pod runs

```bash
kubectl -n hermes get pod -l app.kubernetes.io/name=hermes -o jsonpath='{.items[0].status.containerStatuses[0].imageID}{"\n"}'
kubectl -n hermes exec deploy/hermes -c hermes -- sh -c '/opt/hermes/bin/hermes --version; claude --version; codex --version; gh --version | head -1; kubectl version --client'
```

The digest must match `deployment.yaml` on `main`.

## Qwen Lab

Qwen Lab uses five Hermes profiles. They share the local Muse model through Bifrost.

![Qwen Lead receives a task in chat. For larger jobs it writes a spec and assigns Kanban cards.](../../assets/figures/lab-lead.svg)
![Helpers run assigned cards in the background. A reviewer checks the changes before the lead integrates the results.](../../assets/figures/lab-team.svg)

Your normal Hermes, the `default` profile, does not change.

| Profile | Job |
|---|---|
| `qwen-lab` | The lead. Chat with this one. It splits bigger work into Kanban cards. |
| `qwen-worker` | Does one code card in a git worktree and proves it with tests. |
| `qwen-reviewer` | Reviews a card using only the goal and the diff. |
| `qwen-researcher` | Searches with SearXNG and cites sources, or says NOT FOUND. |
| `qwen-designer` | UI work, checked with browser screenshots. |

For a beginner walkthrough, see [Run the local bot team](hermes-local-bot-team.md).

To use it, open the desktop app and pick `qwen-lab` in the profile list or the Bots tab.
Switch back to `default` for normal work. Lab cards go on the Kanban board `qwen-lab`.

Give jobs to the lead only. The lead writes a one-page spec, makes at most 5 cards, and the last card merges into `main`.
The other bots refuse a multi-step job typed into their chat.

The profiles share the same [model slots](3090-llm-optimization.md). Requests can queue while the slots are busy.

| Guard | What it does |
|---|---|
| `qwen-lab-doctor` cron job, every 5 minutes | Reclaims cards whose worker died (a pod restart kills them), starts ready cards up to 4 at once, and reports blocked cards and helper bots working outside a card. Log: `/opt/data/workspace/reports/qwen-lab/doctor.log` |
| Helpers think at `medium` | Thinking was three quarters of all output at `xhigh` |
| Workers have no subagents | Stop in the desktop app does not reach a running subagent |
| Best-of-3 only after a failure | Three tries cost three times the GPU time |
| No approval prompts in the lab | A waiting prompt stalls the board. The deny list still blocks cluster tools, pushes, merges and cloud coding agents |
| Vision requests | The lab uses the same local model for text and images |

Don't restart the Hermes pod to stop one chat: it kills every running card. The doctor restarts them within 5 minutes, but each bot starts its card over.

To change it, edit `my-apps/ai/hermes/qwen-lab/` and open a PR.
The seed rewrites each lab profile's `config.yaml`, `SOUL.md` and lab skills on every start.

The lab calls Bifrost without a key and has no cloud fallback.
Memory is Hermes's built-in `MEMORY.md`, not Hindsight, so sandbox experiments stay isolated from the main `hermes` Hindsight bank.
Search is SearXNG.
`web_extract` has no local backend, so the lab reads pages with the browser tool.

## Runtime limits and task recovery

### Kanban, search and memory limits

The [Hermes settings](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/config/config.yaml) limit Kanban to four workers across profiles.
Hermes's default scales with node RAM, which gives eight on the current node. The fixed cap bounds background database writes.
Interactive chats and coding subprocesses can still run at the same time.

Hermes searches through the cluster's SearXNG service and extracts pages through Parallel's anonymous free tier.
Extraction depends on that tier's availability and rate limits.

Hindsight uses `/health/live` for liveness and `/health/ready` for readiness.
A database outage removes traffic without restarting memory work.
Native inference uses two threads per pool, with one embedding call and one reranking call at a time.
The [Hindsight Deployment](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/knowledge/hindsight/app/deployment.yaml) caps recalls and background tasks separately.
The asynchronous recall path can wait 120 seconds for saved memories before its background prefetch continues.
The default profile uses synchronous recall, described below, without this retain-drain wait.
These limits reduce contention. They do not guarantee that every save is visible at once.

### Automatic project recall

The default profile recalls Hindsight against the current message before the model answers, including in fresh Desktop remote chats.
`config/hindsight-hermes.json` sets `recall_sync: true` and a 120-second API deadline.
`memory.external_prefetch_timeout: 125` lets that request finish before Hermes stops waiting.
This setting requires the image's guarded timeout bridge for [upstream issue #104405](https://github.com/NousResearch/hermes-agent/issues/104405).

Hermes skips greetings, acknowledgments, and bare slash commands.
For other messages, it removes skill scaffolding and redacts secrets before sending the query.
The plugin uses at most the first 800 characters.
The existing `mid` budget, three fact types, 4096-token result budget, and server ranking remain unchanged.
Hermes fences returned memory as external context in the current model request.
Explicit `hindsight_recall` remains available for narrower queries.

**Known limitation: recall latency.**
Each non-trivial message waits for recall before the model answers.
Over 30 hours on 2026-11-16, 57 completed recalls had a p50 of 34.8 seconds and a p95 of 90.6 seconds.
The CPU cross-encoder scores 300 candidates per recall and uses more than 90% of that time.
The 125-second deadline is a correctness bound, not a performance fix.
It stops Hermes from discarding a slow result; it does not make recall faster.

Hindsight sets `HINDSIGHT_API_RERANKER_LOCAL_BUCKET_BATCHING=true`.
It sorts candidates by length before batching, so scores and results stay identical.
A replay of five real 300-candidate recalls ran 49% faster on average (31% to 60%), measured off-cluster.
Keep the 300-candidate limit (`HINDSIGHT_API_RERANKER_MAX_CANDIDATES`).
`HINDSIGHT_API_RERANKER_MAX_CANDIDATES_LOW=32` keeps low-budget recalls (such as Codex hooks) inside a 10-second deadline while medium and high recalls keep all 300 candidates.
A limit of 100 dropped 2 to 4 of the top 10 results in four of the five replayed queries.
To roll back bucket batching, revert the variable; the Hindsight pod restarts, and no data changes.

An empty result or provider failure supplies no memory context; it does not prove the project has no history.
Historical PR facts still require a current GitHub check before reporting open or merged state.

Run the isolated fake-client regression from the repository root:

```sh
python3 scripts/test-hermes-recall.py
```

Install the dependencies pinned in the `hermes-recall` CI job first.
The runner fetches the deployed plugin revision and runs its existing provider tests with the local regression.
It makes no requests to the production memory bank.
The image smoke test separately checks Hermes initialization, its timeout, and model-request context injection.

After review and deployment, start a fresh remote chat and ask about Radar NG without requesting a memory tool.
Expect recalled context before the first model answer and the Hindsight recall indicator.
Check that the answer uses the correct project and verifies current PR state separately.
Revert the config and image digest together if recall fails or latency is unacceptable.

### Project continuity

Ask "Where did we leave off with Radar NG?" in a fresh chat on any device.
Hermes answers from live Kanban and GitHub state, not from memory.

Each store has one job:

| Question | Source | Why |
|---|---|---|
| Which project is this chat about? | Hermes project registry (`projects.db`) | Maps a chat's folder or a project name to one project |
| What is running, blocked, done or next? | Kanban cards, comments and run summaries | Workers and Hermes write them; they survive restarts |
| Which PRs are open? | `gh pr list`, at the time of the question | GitHub is the only current source |
| Why was a decision made? | Hindsight recall | History and decisions, never status |

```mermaid
flowchart TD
    accTitle: When Hermes adds project status
    accDescr: For a new project chat, Hermes collects Kanban cards and open pull requests. Background runs skip this step.
    A[First message of a new chat] --> B{Kanban worker,<br/>subagent or cron run?}
    B -- yes --> Z[No status block]
    B -- no --> C{Chat folder inside<br/>a project folder?}
    C -- yes --> E[Read that project]
    C -- no --> D{Message names exactly<br/>one registered project?}
    D -- no --> Z
    D -- yes --> E
    E --> F[Kanban: open cards, block reasons,<br/>last notes, last five done cards]
    E --> G[GitHub: open PRs]
    F --> H[Status block added to the user message]
    G --> H
    H --> I[Hermes answers; Hindsight adds decisions]
    I --> J[Milestone: one comment on the card]
    J --> F
```

The hook is `scripts/project-status.py`, set under `hooks.pre_llm_call` in `config/config.yaml`.
It runs on the first turn of a chat only, so routine turns cost nothing.
It opens every database read-only and writes nothing.

**How a chat gets its project.**
A remote Desktop chat has no folder, so Hermes cannot detect the project from a path.
The hook therefore uses two rules, in order:

1. The chat's stored folder is inside a registered project folder. Pick a project in Desktop or let Hermes call `desktop_project` to set it.
2. The first message names exactly one registered project, by name or slug.

A message that names two projects gets no block.
A project name in a later message changes nothing.
The hook never sets the active project or a chat's folder.

**Which cards belong to a project.**
Radar NG cards live on the shared `default` board.
A card belongs to a project when its title starts with the slug (`radar-ng …`) or its `project_id` links to it.
The seed does not bind the `default` board to a project, because a bound board gives every new card that project.

**How progress gets recorded.**
Kanban workers already store a summary for each run.
`config/SOUL.md` tells Hermes to add one card comment per milestone: PR opened, decision, blocker, delegated result, next action.
Routine turns write nothing.

**Add a project.**
Add one line to `scripts/projects.txt`: `slug|name|folder in the pod|GitHub repo|plan file`.
The seed registers a missing slug at the next pod start and leaves an existing project unchanged.

**Check the status by hand.**

```sh
python3 /opt/data/scripts/project-status.py radar-ng
```

Expect a block that starts with `[Project status: Radar NG (radar-ng). Read live from Kanban and GitHub at …]`.

**Acceptance test.** Run it after the PR is merged and the pod is Ready.

1. Open a fresh remote Desktop chat. Ask "Where did we leave off with Radar NG?".
   Expect the open cards and PRs in the first answer, with no tool call for them.
2. Compare the answer with `hermes kanban list` and `gh pr list -R mitchross/radar-ng`. Card ids, states and PR numbers must match.
3. Open a fresh chat. Ask about a Longhorn alert. Expect no project block and no Radar NG cards.
4. In a Radar NG chat, ask Hermes to investigate one bounded question with a subagent and record the result.
   Expect one new comment on the card with the result and the next action.
5. Open another fresh chat and repeat step 1. Expect the comment from step 4 as that card's last note.
6. After the next pod restart, repeat step 1. Expect the same cards.

The unit tests cover steps 1, 3 and 6 without the cluster:

```sh
python3 -m unittest discover -s scripts/tests -p test_hermes_project_status.py -v
```

**Limits.**

- Step 4 depends on the model following the `SOUL.md` rule. Nothing forces the comment.
- The block is a first-turn snapshot. In a long chat, Hermes must run the script again before it states status.
- Hindsight recall is not filtered by project. The block tells Hermes to take status from Kanban and GitHub only.
- A subagent whose first message names a project can receive the block; the hook skips only sessions that record a parent.
- The hook reads Hermes databases directly. After a Hermes update, run the script by hand; an empty result means the schema changed.

**Roll back.**
Revert the PR. The pod restarts and the hook stops.
The `radar-ng` project record stays in `projects.db`; remove it with `hermes project archive radar-ng` if you want it gone.
No Kanban card, session or memory changes.

### Broader Hermes goals

Keep one hosted Hermes agent with central chats, session history, skills, and the existing Hindsight bank.
Desktop remains in remote mode.
The seven Advanced Delegation routes select worker models; they do not trigger project recall.
Keep the pod terminal as the default execution environment.
Selected Mac and CachyOS execution through SSH remains a separate goal, subject to verified access and execution boundaries.
Automatic recall does not require another memory store, a local thinking agent, or an orchestration framework.

### Blocked cards that move on their own

Two script-only jobs run every 15 minutes and read the board from `kanban.db`.

- `cron/radar-kanban-unlock.py` covers every repo. It reads the pull requests that a card's block reason names.
  After they merge and Argo CD runs the talos ones, it sends the card back to a worker for the remaining steps.
  If Argo CD is not Healthy after 6 hours, the worker gets the card with the names of the failing apps.
- `cron/alertmanager-watch.py` completes a blocked alert card after its alerts stay quiet for 6 hours.
  It prints the last finding, so reopen the card if that finding still needs work.
  Alerts that say only "the shed node is offline" share one card per outage. An outage ends after 6 hours without one.

Neither job touches a card that was created blocked. An app repo's own release arrives later, through its version bump pull request.

### Recover a blocked Kanban task

At startup, [Kanban recovery](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/scripts/reconcile-kanban.py) checks ready tasks whose latest worker crashed.
It uses Hermes's own PR guard and blocks guarded tasks through the supported CLI.
It keeps the task history and the PR links.
An expired guard or an explicit handoff keeps the task eligible for dispatch.

For a blocked task, open the Hermes dashboard terminal and run:

```bash
hermes kanban show <task-id>
hermes kanban diagnostics --task <task-id>
```

1. Inspect the linked PR and the worker's last result.
2. Verify live that prerequisite deployments are in place before you continue dependent work.
3. Use the dashboard review workflow when the existing implementation is ready for review.
4. Use an explicit handoff to the intended reviewer or implementer when the task needs more work.

Reassigning a task to the same profile does not clear the PR guard.
Keep a task blocked while it needs the owner's review or a prerequisite deployment.

### Worker receipt timeout

Hermes hard-codes a 20-second worker receipt deadline. The upstream issue is open at v0.23.0.
A database stall can end a turn with `worker_receipt_timeout` even with the limits above.
Track [upstream issue 147839](https://github.com/NousResearch/hermes-agent/issues/147839) before you treat persistence failures as resolved.
Retest persistence and concurrent compression after an upstream fix reaches the pinned image.

### Backup deadline

The Hermes backup staging deadline is one hour. The shared storage class and the six-hour schedule are unchanged.
The next scheduled run retries a failed backup.
Check the resulting `Snapshot` and the mover logs. A longer deadline cannot repair unavailable storage.

### After you change these limits

1. Check task diagnostics, both Hindsight probe endpoints, and the next backup.
2. Confirm that new logs contain no persistence failures during concurrent chat and compression.
3. If reliability gets worse, revert the PR through Git.
4. Inspect the current task status before you resume work.

A configuration rollback does not unblock tasks that startup recovery parked.

## Skill recovery

The seed restores skills on every start, so a rebuilt volume gets its skills back without manual work.
It reads these files from the checkout's fetched `origin/main`:

| Recovery source | What it restores |
|---|---|
| `home/.agents/skills/` (`skills.external_dirs`) | Shared skills used across Mac, CachyOS, and K8s Hermes (cloned in `seed.sh`, refreshed hourly by `cron/home-pull.py`) |
| `skills/snapshot.json` | 6 active official Hermes Hub entries (including `antigravity-cli`) |
| `scripts/external-skills.txt` | Cluster-only GitHub pins (empty while shared skills live in `home`) |
| `skills/library/` | Saved cluster-specific skill directories, including local edits and archived copies |

The [skill inventory](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/skills/README.md) lists the active split between `home` and cluster-only skills.

The seed works in this order:

1. It restores missing library skills.
2. It imports missing registry skills as uid 10000 with `hermes skills snapshot import --force`.
3. It skips snapshot entries whose names a pin also installs. Pinned skills stay pinned.

The force flag allows caution findings without a confirmation prompt.
Upstream's block on dangerous community skills still applies.

Existing registry and library copies keep their local edits.
Commit-pinned external skills reinstall only when their source SHA changes.
The library keeps the old `notion` skill, because its registry identifier does not work. Upstream split it into `notion-apps` and `notion-cli`.
Pstack's `tdd` and `teach` keep the aliases `pstack-tdd` and `pstack-teach`.

### The last-good archive

After a successful seed, `/opt/data/.skills-last-good.tgz` holds the skill files and the Hub lock.
The seed replaces this archive atomically, so an interrupted save cannot leave a half-written archive.
The archive excludes disposable Hub cache and quarantine files.

If the Git fetch fails or a registry import is incomplete, the seed logs the failure.
It then restores missing skills from the last-good archive.
It does not replace local edits, and it does not replace the last-good archive after a failure.

Look for `imported from Git snapshot` or `registry unreachable, restored last-good` in the seed logs.
If no usable archive exists, the logs say so.
These failures do not block the init container.

### Limits of skill recovery

- A fresh PVC without a checkout or a last-good archive needs network access to recover all skills. This is not an offline bootstrap bundle.
- The final drift log lists volume skills that are absent from both the Git inventory and upstream's bundled skills. This log is for information. It never deletes skills or fails the init container.
- A revert of the seed change leaves the installed skills and the archive on the PVC.

## Troubleshooting

| Symptom | Check |
|---|---|
| `CreateContainerConfigError` | Run `kubectl -n hermes describe externalsecret hermes-secrets`. A 1Password field is missing |
| Webapp login loops back to the sign-in page | `webapp.public_url` in `config/config.yaml` must equal the route hostname |
| Status shows the gateway registered but down | `HERMES_GATEWAY_BOOTSTRAP_STATE=running` must be set in `deployment.yaml` |
| Hermes says `claude` or `codex` is not found | Restart the pod. The seed relinks the tools into `/opt/data/home`. Test through Hermes's terminal, not only with `kubectl exec` |
| An agent says it is not logged in | Repeat [Log the coding agents in once](#log-the-coding-agents-in-once) for Codex or `gh`. For Claude, check `claude-code/oauth_token` in 1Password. There is no fallback agent, so Hermes stops and hands you the prompt |
| The seed init container fails | Run `kubectl -n hermes logs deploy/hermes -c seed`. Clone and plugin failures only warn. A config copy failure stops the pod |
| `hermes-data` stays `Pending` | Check the `Restore` status and the storage events. Never delete the PVC |
| Agent tools fail with `[Errno 28] No space left on device` | Run `kubectl -n hermes exec deploy/hermes -- df -h /opt/data`. Coding agents keep whole Rust `target/` trees under `/opt/data/home/.local/share/agent-worktrees`. Seven of them wrote 79Gi in one hour, which is why the volume is 200Gi. The `worktree-gc` sidecar deletes build output that no build touched for 6 hours, including nested `rust/target` and `web/node_modules`. Read its log with `kubectl -n hermes logs deploy/hermes -c worktree-gc`. Caches and Rust intermediates live on the scratch ephemeral volume (`df -h /opt/scratch`) |
| `hermes peer list` shows `[NO KEY]` | `peer_mac_key` or `peer_cachy_key` is missing from the 1Password `hermes` item, or the pod started before the key synced. Check that `hermes-secrets` is `SecretSynced`, then restart the pod when no agent work runs |
| A peer health check returns `000` | Curl exit 7 (refused) means the gateway is down on that machine or its firewall rejects `8642`. Exit 28 (timeout) usually means `ufw` or Firewalla drops it. Run `hubble observe --server hubble-relay.kube-system.svc:80 --namespace hermes --port 8642`: `FORWARDED` means Cilium allowed it and the block is outside the cluster |
| Readiness flaps while a build runs | The process that serves `/api/status` also runs Cargo and Jest. The readiness probe allows 5 s. Do not shorten it, because a shorter timeout removes the endpoint during heavy work |

## Backups and rollback

```bash
kubectl -n hermes get snapshotpolicy,snapshotschedule,restore,snapshot
```

A `Snapshot` must reach `Succeeded` with nonzero files before you rely on a restore.
The [kopiur backup architecture](../storage/kopiur-backup-architecture.md) explains the backup and restore flow.

To roll back a change, revert the PR. Argo CD recreates the pod from the previous image, and the volume keeps sessions and memories.

**Never delete the app directory as a rollback.** Argo CD can prune the volume.

## Node loss

Hermes is a single writer. Sessions, cron and Codex state are SQLite files on `hermes-data`.
For that reason it runs 1 replica with `Recreate` and cannot run two active pods.
Availability comes from fast failover, not from a second pod.

- The volume must keep 2 Longhorn copies on different nodes. An older volume can still have 1. Check with `kubectl -n longhorn-system get volumes.longhorn.io <pvc> -o jsonpath='{.spec.numberOfReplicas}'` and raise it to 2.
- The pod tolerates `not-ready` and `unreachable` for 30 s (the default is 300 s), then reschedules. Longhorn's `node-down-pod-deletion-policy` detaches the volume. Expect 1 to 2 minutes for eviction, attach and start.
- A failover to a node without the image pulls the ~7 GB `hermes-dev` image first. Expect a few extra minutes.
- The `hermes-data` volume has offline rebuilding disabled. With it on, Longhorn attaches a degraded, detached volume to another node to rebuild it and holds it there, so the new Hermes pod cannot attach. The global setting stays on for kopiur clones. Longhorn stores this setting per volume, not in Git. Apply it again after the volume is recreated:

    ```bash
    kubectl -n longhorn-system patch volumes.longhorn.io "$(kubectl -n hermes get pvc hermes-data -o jsonpath='{.spec.volumeName}')" \
      --type merge -p '{"spec":{"offlineRebuilding":"disabled"}}'
    ```

- Do not move `hermes-data` to NFS or SMB. SQLite locking is unsafe there, and TrueNAS would become a single point of failure.

## Known limits

- Every device on the home LAN or the tailnet can reach the dashboard login.
- The dashboard terminal can use the pod logins for Claude Code, Codex, Antigravity, GitHub and Gitea. Treat the password like an SSH key.
- The pod's GitHub login can reach every repo of the account.
- Coding agents run with their approval prompts off. The [Hermes service account](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/rbac.yaml) has `cluster-admin` access. It can read Secrets and edit workloads.
- The pod holds Tier 2 peer bearer keys (`HERMES_PEER_MAC_KEY`, `HERMES_PEER_CACHY_KEY`) for `:8642` access to the Mac and CachyOS spokes; each spoke enforces its own `approvals.deny` globs blocking `~/programming/work`, main-branch pushes, and PR merges.
- The Omni Operator key, `ssh pi` (passwordless sudo) and coding agents with approvals off share one trust boundary. The ask-first rules are agent instructions, not enforced controls.
- Keep Proxmox host changes and Longhorn evictions under owner control. The Kubernetes permissions allow Longhorn edits.
