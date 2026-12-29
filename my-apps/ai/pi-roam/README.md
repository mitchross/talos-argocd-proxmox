# Pi Roam

[Pi Roam](https://pi.dev/roam) 1.12.0 (public alpha) at `https://roam.vanillax.me`, on the internal gateway only.
It is a web workspace for Pi agents. The Pi Roam server in Kubernetes sends model requests, even from a desktop window.

## Before merge

`pi-roam-namespace-baseline` must be live first: `kubectl get ccnp pi-roam-namespace-baseline`.

## First sign-in

There is no password. Make a one-time owner link, which lasts 10 minutes:

```bash
kubectl -n pi-roam exec deploy/pi-roam -- pi-roam login --link
```

Replace `http://127.0.0.1:8799` in the link with `https://roam.vanillax.me`, then open it.
Pi Roam also prints a link at each start. The container command redacts it, so it never reaches the pod log or Loki.

## Choose a model

Open the model picker in the message box. Both cluster models use [Bifrost](../bifrost/) with no cloud fallback.

| Pi Roam label | Bifrost model ID |
| --- | --- |
| Cluster RTX 3090 · Muse Glimmer 1.5 30B | `llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored` |
| Cluster RX 6800 · Nemotron Cascade-3 30B-A3B | `llamacpp-amd/nemotron-cascade-3-30b-a3b` |

For tool calls on Nemotron, choose **Medium**. With thinking **Off**, it can guess a file's contents instead of requesting a read.

The cluster cannot reach a model on your desktop. In this workspace, `127.0.0.1` points to the Pi Roam pod.

### Optional ChatGPT subscription

Only connect a personal account in a trusted workspace. Pi Roam stores the provider login on the server.
Open the place's **Settings → + New → Model provider → OpenAI Codex → Sign in**.
Approve access with ChatGPT, then choose **Make** in Pi Roam.
Select **GPT-6.3 Astra** if your account offers it.
Pi Roam sends that session's model requests directly to OpenAI and still runs the agent in Kubernetes.
See [Pi Roam model providers](https://github.com/earendil-works/pi/blob/v1.12.0/apps/roam/plugins/providers/README.md#for-people).

## Security

- Pi Roam has no sandbox. An agent can read everything in `/data`, including saved provider logins and Pi Roam's own secrets key.
- The pod runs as uid 1000 with no capabilities, a read-only root filesystem and no service account token.
- It reaches Bifrost, DNS and public HTTPS. It cannot reach the LAN, the API server or other apps.
- Public HTTPS is open, so an agent can still send `/data` content out. Give it only narrow Git tokens.

## Updates

The image is a community build, [javierarrieta/pi-roam-image](https://github.com/javierarrieta/pi-roam-image), pinned by digest.
Renovate never automerges it. Take a kopiur snapshot before each bump: a newer release may change the data format.
