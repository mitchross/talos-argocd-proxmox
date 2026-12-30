# Where does Pi Roam run?

A browser tab and a desktop shortcut to this site open the same cluster workspace.
Use Pi CLI in a local terminal when you need files on your computer.

![A terminal session edits your local checkout. The browser controls a Pi Roam pod with its own files.](../../assets/figures/roam-files.svg)
![Pi Roam sends local requests through Bifrost. The OpenAI Codex provider requires a separate sign-in.](../../assets/figures/roam-provider.svg)

[Copy Pi Roam context](../../ai-context.md#pi-roam) · [Compare agents](pi-agent-local-dev.md) · [Explore model routes](../../learn/model-routes/index.html)

## Choose a local model

Open the [internal workspace](https://roam.vanillax.me) with an owner account.
Use the [access guide](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/pi-roam/README.md) for the first sign-in.

1. Open the model picker in the message box.
2. Choose **Cluster RTX 3090 · Muse Glimmer 1.5 30B** or **Cluster RX 6800 · Nemotron Cascade-3 30B-A3B**.
3. Ask for the working directory. Check that it belongs to the intended workspace.

Use **Medium** thinking for Nemotron tool calls.
Roam configures 131,072 context tokens for Muse and 32,768 for Nemotron.
These client limits differ from the memory pools that the servers share across requests.
See [how Bifrost routes cluster requests](index.md) to compare Roam and Hindsight.

If a choice is missing, compare the [model list](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/pi-roam/models.json) with the revision in Argo CD.
Check the running picker after sync. A model in [Bifrost](model-catalog.md) alone does not add an entry to Roam.

## Use a subscription

**Roam has no sandbox.** An agent can read saved provider credentials and send data over public HTTPS.
Use only a trusted workspace. Limit Git tokens to the required repos and permissions. Check the [network policy](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/pi-roam/network-policy.yaml) before you connect an account.

1. Open Settings in Roam.
2. Select **+ New**, then **Model provider**.
3. Choose **OpenAI Codex** and sign in with ChatGPT.
4. Check the account name. Choose **Make** to add the provider.
5. Select a model your account lists, such as GPT-6.3 Astra.

Check the active provider before sending a prompt. Codex sends the request to OpenAI.
If the account lacks access, switch back to Muse. Local requests never switch to Codex automatically.

[Provider instructions](https://github.com/earendil-works/pi/blob/v1.12.0/apps/roam/plugins/providers/README.md#for-people) · [Account access](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)

## Keep workspaces separate

The cluster pod has no Kubernetes service account token. Its network policy blocks the desktop LAN.
A loopback address in the pod points back to the pod. It cannot reach Strata on your computer.

Use [Hermes](hermes.md) for scheduled cluster checks.
For a task that moves between tools, carry a [short handoff](../../ai-context.md#resume-a-project).
A provider sign-in does not copy files, skills, Hindsight access or chat history.
