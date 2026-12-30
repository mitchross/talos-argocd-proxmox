# One map for all your repos (the home repo)

Where should an agent change a deployment when another Git repo holds the app code?
A map in the `home` repo points to the right checkout.
The map tells the agent where to look. Each project's own instructions tell it how to make the change.

![For a cross-repo task, an agent reads the optional home map to locate the owning Git repo.](../../assets/figures/repo-map.svg)
![The destination Git repo contains its own instructions. The agent opens a pull request there.](../../assets/figures/repo-rules.svg)

[Watch the example](#watch-an-agent-use-the-map) · [Make your own map](#make-your-own)

The idea comes from Matt Pocock's [The Home Repo Pattern](https://www.aihero.dev/the-home-repo-pattern).

!!! tip "This repo works without it"
    You do not need a home repo to use this repo. Its own `AGENTS.md` and `CLAUDE.md` carry every rule an agent needs here.
    The one line that mentions `home` says "if it exists". The `test_home_repo_optional.py` check fails CI if that ever changes.

## The problem

An agent sees only the repo it starts in.
Ask it, from an app repo, to deploy that app, and it does not know where the cluster repo lives or which folder deploys the app.
It either guesses, searches every folder on the disk, or asks you. The fix most people try is to copy the same notes into every repo. The copies then drift apart.

## How the home repo fixes it

1. Make one repo, `home`, with no app code in it.
2. Put a map in it: one line per repo with what it does, where it is cloned and how to clone it.
3. Give every agent one rule: "for work across repos, read `home` first."
4. Leave each repo's own rules in that repo. The map points; it never copies.

One map line looks like this:

```text
- radar-ng (weather radar app): git@github.com:mitchross/radar-ng.git.
  Deployed from my-apps/personal-projects/radar-ng in talos.
```

## Watch an agent use the map

<div class="pacman-demo"></div>

The same walk, as steps:

1. You ask, from the `radar-ng` repo: "deploy my change."
2. The agent's rules say "cross-repo work? Read `home` first."
3. It reads the map. The map says talos is the cluster and `radar-ng` deploys from `my-apps/personal-projects/radar-ng`.
4. It reads the talos rules: pull requests only, and Argo CD deploys.
5. It goes straight to the deploy folder, bumps the image and opens a pull request.

The map is about 40 lines. An agent reads it only when a job crosses repos, so a one-repo job costs nothing extra.

## Where each agent gets the rule

| Agent | Where it runs | How it loads `home` rules and shared skills |
|---|---|---|
| Claude Code, Codex, Antigravity (`agy`), Pi | Mac & CachyOS | [chezmoi](https://www.chezmoi.io/) clones `home` to `~/programming/home` (`.chezmoiexternal.toml`) and `run_after_link-home-skills.sh` symlinks every skill in `~/programming/home/.agents/skills/*` into `~/.agents/skills/` and `~/.claude/skills/`, so every tool sees them regardless of which repo you open. |
| Local Hermes (peer spokes) | Mac & CachyOS | `private_dot_hermes/modify_config.yaml` adds `~/programming/home/.agents/skills` to `skills.external_dirs`. |
| K8s Hermes | Pod in this cluster | `SOUL.md` points at `/opt/data/workspace/home`, `config/config.yaml` loads `/opt/data/workspace/home/.agents/skills` via `skills.external_dirs`, `seed.sh` clones/pulls on start, and `cron/home-pull.py` fast-forwards hourly. |
| Claude Code, Codex, Antigravity (`agy`) | Inside the K8s Hermes pod | `config/agent-rules.md` gives the global rules; `seed.sh` and `cron/home-pull.py` symlink `/opt/data/workspace/home/.agents/skills` into `/opt/data/home/.agents/skills` and `/opt/data/.claude/skills/`. |

Repos live at `~/programming/<repo>` on a PC and at `/opt/data/workspace/<repo>` in Hermes. The map uses the same rule on both.

## What goes in `home`

| Put it in `home` | Keep it in the repo |
|---|---|
| The repo map | Anything the repo needs to work on its own |
| Skills you use in two or more repos | Skills for one repo only (for example `new-app` here) |
| Private notes that span repos | Build, test and deploy rules |

Keep `home` private if your map names private repos. Keep secrets out of it either way.

## Make your own

1. Create a private repo called `home`.
2. Add `AGENTS.md` that says what the repo is for, and `repo-map.md` with one line per repo.
3. Add one rule to each agent's global rules: "for work across repos, read `~/programming/home/AGENTS.md` first."
4. In any public repo, word the pointer as "if `~/programming/home` exists, read it". People who clone only that repo then lose nothing.
5. When you add, rename or archive a repo, update the map in the same change.

## Source of truth

- [`AGENTS.md`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/AGENTS.md): the optional pointer in this repo.
- [`my-apps/ai/hermes/scripts/seed.sh`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/scripts/seed.sh) and [`cron/home-pull.py`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/cron/home-pull.py): clone, refresh, and link `home` skills for Hermes and pod coding agents.
- [`scripts/tests/test_home_repo_optional.py`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/scripts/tests/test_home_repo_optional.py): keeps this repo usable without `home`.
