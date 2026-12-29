---
hide:
  - navigation
  - toc
---

# Give an agent context

Pick one topic for a chat. Each summary includes the Git repo, the facts behind the drawings and the files to check.

[Reading map](../llms.txt) · [Visual guide](index.md)

## Copy one topic

Open a topic. Copy the JSON block into your chat. Check live state before acting on a model's answer.

<!-- topics -->

## Work in a checkout

Start with `llms.txt`. Read the matching file under [docs/context](https://github.com/mitchross/talos-argocd-proxmox/tree/main/docs/context).
Resolve its paths from the Git repo root. Each key under `figures` names an SVG in `docs/assets/figures/`.

For example, ask an agent to read [local-ai.json](context/local-ai.json) and check the Hindsight model routes against the deployment.
The file contains the routes and source paths. The SVG contains the drawing.

Follow [AGENTS.md](https://github.com/mitchross/talos-argocd-proxmox/blob/main/AGENTS.md) for changes.
Keep credentials and private inventory out of public context files.
