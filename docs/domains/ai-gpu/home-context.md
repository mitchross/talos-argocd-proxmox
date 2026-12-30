# How an AI agent uses the home repo

How can an agent working on an app find its deployment in another repo?
In this setup, `home` is a private Git repo that sits beside the projects.
It gives the agent a map and reusable instructions, called skills.

![The home map leads the AI agent to the deployment repo. Hindsight notes are optional. Git requests B but one pod runs A, so the rollout is incomplete.](../../assets/home-context.svg)

[Open the diagram](../../assets/home-context.svg). The versions in this example are fictional. You can follow it without cluster access.

## What does the AI actually see?

**Context** is the information available to the model for its current answer.
An AI agent such as Codex or Claude Code can use tools to read files, search memory and check a service.
It passes relevant results to the model along with your request and instructions.

In a shell, `~` stands for your user directory. The `home` repo below is a separate folder inside it.

```text
~/programming/
├── home/
│   ├── AGENTS.md           When to look across projects
│   ├── repo-map.md         Where each project lives
│   └── .agents/skills/     Procedures shared across projects
├── radar-ng/               App code
└── talos-argocd-proxmox/   Deployment files and local rules
```

Opening an app repo does not fetch the other repos or load every file into the conversation.
If a web chat has no access to your files, share only the excerpts it needs.

## Follow one question

1. Ask "Is the RadarNG tile server running version B? Check without changing anything."
   The agent starts in the app repo. Its cross-project instructions point to the home map.
   The map identifies [the deployment folder](https://github.com/mitchross/talos-argocd-proxmox/tree/main/my-apps/personal-projects/radar-ng) in the `talos-argocd-proxmox` repo.
   If you know that folder, start there.
2. Follow the [deployment repo's rules](https://github.com/mitchross/talos-argocd-proxmox/blob/main/AGENTS.md).
   Its [verify-deploy procedure](https://github.com/mitchross/talos-argocd-proxmox/blob/main/.claude/commands/verify-deploy.md) checks that the pull request merged.
   Argo CD applies changes from Git. The agent checks whether Argo CD synced a revision that includes the merge.
3. Compare the requested version with the running version.
   The [tile server manifest](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/personal-projects/radar-ng/tile-server/deployment.yaml) specifies the intended container image.
   The agent checks the image on each pod, the unit Kubernetes runs.
   In the example, one pod still runs A. The rollout to B is incomplete.

The dashed arrow shows optional memory. Hindsight can return notes from earlier sessions.
A note can suggest what to check. The answer depends on the evidence the agent can read today.

| Evidence available | What the agent can report |
| --- | --- |
| An earlier note says B worked | The note describes a past result. The current state is unknown. |
| Git requests B, with no cluster access | B is the intended version. The running version is unknown. |
| Every pod reports B | The images match. Check Argo CD, restarts and the changed behavior before reporting success. |

## What carries over to another project?

On a desktop, the configuration tool chezmoi updates the local checkout. A setup script links shared skills into the agent's skill directories.
Hermes, the AI agent running in Kubernetes, reads its own checkout. An hourly job tries to update it.

The agent can match your request to a skill description and read that skill's instructions. Each project still supplies its own rules.

For example, ask the agent to draw the rollout in the README.
The shared `illustrate` skill guides the drawing. The project's files supply the facts.
The author commits the diagram and Markdown together. Readers can open both without the private repo.

Sharing a skill does not transfer a chat, grant cluster access or connect a memory service.
Private Git permissions control who can clone `home`. An agent with local access can still include file contents in a model request.
For a handoff, give the next agent the question, the files you checked and the remaining uncertainty.
Leave out credentials and private repo URLs.

[See how to set up the map and share one skill](https://mitchross.github.io/talos-argocd-proxmox/domains/ai-gpu/home-repo/).
