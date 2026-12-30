---
hide:
  - navigation
  - toc
---

# Give an agent context

Give a web chat one [topic](#copy-one-topic) or [resume a project](#resume-a-project) with a coding agent.
Each topic lists the files behind a diagram. Check the running service before you rely on its configuration.

[Workspaces](#workspaces) · [Pi Roam](#pi-roam) · [GPU routes](#local-ai) · [Memory](#agent-memory) · [Reading map](../llms.txt)

![A desktop and the Hermes pod each run Codex, Claude Code and Antigravity with separate sign-ins.](assets/figures/coding-tools.svg)
![Strata uses the desktop RTX 3090. Bifrost sends cluster requests to a separate RTX 3090 or the RX 6800.](assets/figures/desktop-cluster.svg)

[Choose an agent](domains/ai-gpu/pi-agent-local-dev.md) · [Open the Pi Roam guide](domains/ai-gpu/pi-roam.md) · [Trace a GPU request](domains/ai-gpu/index.md)

## Resume a project

[See how an agent uses the home repo](domains/ai-gpu/home-context.md) to find a database or study another app’s code and tests.

![chezmoi sets up desktops. The optional home repo supplies shared skills and a map. Each project owns its rules.](assets/figures/agent-setup.svg)
![Search Hindsight for the project and error. Check the dated fix against Git and the running service.](assets/figures/agent-recall.svg)

<details markdown="1">
<summary>Resume a bug from five weeks ago</summary>

Start in the project if you know the repo. Use the [home map](domains/ai-gpu/home-repo.md) to find it otherwise.
Read its instructions. Ask a connected agent to do this.

> Search Hindsight for this project and the error message. Find the last verified cause and fix.
> Check the pull request, current code and running service. Tell me what still applies and which check comes next.

In ChatGPT, Claude or Gemini on the web, paste one topic and a short handoff.
The topic gives the chat public facts. It does not connect the chat to Hindsight or copy conversations between accounts.

Include the project, goal, last verified result, evidence and next check.
Leave out credentials, private addresses, raw chats and employer work.

</details>

<details markdown="1">
<summary>What does Hermes remember?</summary>

[Hermes](domains/ai-gpu/hermes.md) keeps standing preferences in its profile.
It uses the `hermes` bank, a collection in Hindsight, for dated decisions and verified fixes.
Put repeatable procedures in the project's docs.

The [weekly audit](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/cron/memory-audit.py) retries eligible failed saves and consolidations.
It queues stale page updates and opens a review task. Check that each job finished before relying on the page.

</details>

<details markdown="1">
<summary>Does the Codex deprecation notice mean a save failed?</summary>

The notice identifies the older Hindsight plugin. It does not report the result of a save.
The [Hermes startup repair](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/scripts/repair-hindsight.py) restores a missing Python module.

Check the active plugin and bank. Save a harmless test phrase in an approved repo.
Recall it in a fresh session. If recall fails, inspect the hook error and the save job.

Before [changing plugins](https://hindsight.ai/oss/sdks/integrations/coding-agents#migrating-from-the-per-agent-plugins), review the bank mapping and which local transcripts the plugin would import.
Exclude private work first. Avoid two plugins saving the same session.

</details>

## Copy one topic

Open a topic. Copy its JSON into the chat. Check live state before acting on the answer.

<!-- topics -->

## Work in a checkout

Start with `llms.txt`. Read the matching file under [docs/context](https://github.com/mitchross/talos-argocd-proxmox/tree/main/docs/context).
Resolve its paths from the Git repo root. Each key under `figures` names an SVG in `docs/assets/figures/`.

For example, ask an agent to read [local-ai.json](context/local-ai.json) and check the Hindsight model routes against the deployment.
The file contains the routes and source paths. The SVG contains the drawing.

Follow [AGENTS.md](https://github.com/mitchross/talos-argocd-proxmox/blob/main/AGENTS.md) for changes.
Keep credentials and private inventory out of public context files.
