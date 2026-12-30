# Home repo and shared skills { #one-map-for-all-your-repos-the-home-repo }

How can an agent working in one project find code, tests or configuration in another?

I keep a private Git repo called `home` beside my projects. Its map tells the agent where to look.
Its shared skills give the agent procedures it can use in several projects.

[Trace RadarNG’s database connection](home-context.md#where-does-radarng-track-busy-stations) or [adapt a pattern for a new app](home-context.md#how-can-a-new-app-learn-from-radarng).
The diagrams below show how to find the repo for a deployment change.

![For a cross-repo task, an agent reads the optional home map to locate the owning Git repo.](../../assets/figures/repo-map.svg)
![The destination Git repo contains its own instructions. The agent opens a pull request there.](../../assets/figures/repo-rules.svg)

[Watch the map in action](#watch-an-agent-use-the-map) · [Share a skill](#how-shared-skills-work) · [Make your own](#make-your-own)

The idea comes from Matt Pocock's [The Home Repo Pattern](https://www.aihero.dev/the-home-repo-pattern).

!!! tip "You can use Talos on its own"
    The public repo includes its instructions, diagrams and source files. You can follow this guide without access to my private repo.

## The problem

RadarNG’s code names a database setting. Talos defines where that database runs.
A new app might need RadarNG’s approach to coordinating workers. An agent needs a way to find the relevant files in either direction.

## How the home repo fixes it

I keep one entry per project. I describe what the project does, where its code lives and which repo configures it.
When a project moves, I update its entry.

The folder named `home` is a normal Git checkout. On a desktop it sits under `~/programming/`.
Here `~` means your user directory. The example shows one possible layout inside it.

```text
~/programming/
├── home/
│   ├── AGENTS.md              When to consult the map
│   ├── repo-map.md            Which project owns each change
│   └── .agents/skills/        Procedures shared across projects
├── radar-ng/                  App code
└── talos-argocd-proxmox/      Deployment manifests and docs
```

A map entry can point to a public app and its deployment folder.

```text
- radar-ng (weather radar app): git@github.com:mitchross/radar-ng.git.
  Deployed from my-apps/personal-projects/radar-ng in talos.
```

## Watch an agent use the map

This example changes a deployment. A lookup can stop after the agent reads the relevant files.

<div class="pacman-demo"></div>

1. Start in `radar-ng` and ask the agent to deploy the change.
2. The agent checks its cross-repo instructions and reads the map.
3. It finds [the deployment folder](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/personal-projects/radar-ng) in Talos.
4. It reads the Talos instructions and checks the current image.
5. It proposes the image change in a Talos pull request. Argo CD reads the change after merge.

## How shared skills work

Suppose you ask an agent to **show how a cache hit avoids a database call** in a project's README.
A skill is a folder of instructions the agent can use for a task. The same skill can work in several projects.

![The author uses a local skill to write a guide and save its diagram in the public project.](../../assets/figures/skill-author.svg)
![The reader opens both files from the project. The private map and skill stay with the author.](../../assets/figures/skill-reader.svg)

1. **Install once per machine.** Link the skill folder into a directory the agent scans, or configure an extra skill directory.
2. **Ask in the project.** The agent can match the request to the skill description. Opening the project does not fetch `home` or read the entire map.
3. **Check the code.** Trace a hit and a miss. Keep the cache, API and database in the same positions in both drawings.
4. **Commit the result.** Save the SVG beside the project's docs. Link it from the README with a relative path and descriptive alt text.

### Try it in your own project

Save this example as `compare-paths/SKILL.md`. It works as a single file.

```markdown
---
name: compare-paths
description: Use when documenting two outcomes of the same request in a README.
---

Trace both paths through the code. Identify the condition that changes the result.
Draw both paths with the same labels and positions. Mark the calls each path skips.
Save the diagram in the project and link it from the README.
```

Put the `compare-paths` folder in [Codex's user skills directory](https://developers.openai.com/codex/skills/) (`~/.agents/skills/`)
or [Claude Code's personal skills directory](https://code.claude.com/docs/en/skills) (`~/.claude/skills/`).
Open a project with a cache. Ask “Use compare-paths to show a cache hit and a miss in the README.”
Check the diagram against the code before you share it.

### Share the skill itself

Send the skill folder if a friend wants to reuse the instructions.
A larger skill such as `illustrate` also needs the files its instructions reference.

```text
illustrate/
├── SKILL.md
├── assets/
│   └── components.svg
└── references/
    ├── design-rules.md
    └── storytelling.md
```

Check each file for private names, paths and credentials. Follow the links from `SKILL.md` in a fresh copy.
Keep the repo map, agent history and `.git` directory out of the archive.

## How skills reach each agent { #where-each-agent-gets-the-rule }

| Environment | How skills reach the agent |
| --- | --- |
| Desktop coding agents | [chezmoi](https://www.chezmoi.io/) refreshes the checkout. A script links each skill under `~/.agents/skills/` and `~/.claude/skills/`. |
| Desktop Hermes | `skills.external_dirs` points to `~/programming/home/.agents/skills`. |
| Hermes in Kubernetes | The startup script prepares `/opt/data/workspace/home`. An [hourly job](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/cron/jobs.txt) tries a fast-forward. Hermes reads the skills through `skills.external_dirs`. |
| Coding agents in the pod | The same job refreshes links for the coding agents. Their instructions say when to read the map. |

Check the skill list in the target project. If two skills share a name, check which file the agent loads.

## What goes in `home`

| Put it in `home` | Keep it in the repo |
|---|---|
| The repo map | Anything the repo needs to work on its own |
| Skills you use in two or more repos | Skills for one repo only (for example `new-app` here) |
| Instructions for finding other projects | Build, test and deploy rules |

Keep `home` private if your map names private repos. Keep secrets out of it either way.

## Make your own

1. Create a private Git repo called `home` beside your projects.
2. Add one line per project to `repo-map.md`. Include its purpose, clone URL and deployment location.
3. Describe when to use the map in `home/AGENTS.md`. Add the optional instruction below to your agent's own rules.
4. When a project moves, update its map entry in the same change.

```text
If ~/programming/home exists, read its AGENTS.md and repo-map.md to find a project or work across repos.
Read the destination project's instructions before making changes.
```

**Test with a clean checkout.** Open the public project in a separate environment without `home`.
Check that its README, diagrams and documented build steps work there.

## Source of truth

- [`AGENTS.md`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/AGENTS.md): the optional pointer in this repo.
- [`my-apps/ai/hermes/scripts/seed.sh`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/scripts/seed.sh) and [`cron/home-pull.py`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/cron/home-pull.py): clone, refresh, and link `home` skills for Hermes and pod coding agents.
- [`scripts/tests/test_home_repo_optional.py`](https://github.com/mitchross/talos-argocd-proxmox/blob/main/scripts/tests/test_home_repo_optional.py): keeps this repo usable without `home`.
