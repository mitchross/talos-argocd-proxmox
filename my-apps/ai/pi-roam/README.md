# Pi Roam

[Pi Roam](https://pi.dev/roam) 1.12.0 (public alpha) at `https://roam.vanillax.me`, on the internal gateway only.
It is a web workspace for Pi agents. It uses the local model through Bifrost.

## Before merge

`pi-roam-namespace-baseline` must be live first: `kubectl get ccnp pi-roam-namespace-baseline`.

## First sign-in

There is no password. Make a one-time owner link, which lasts 10 minutes:

```bash
kubectl -n pi-roam exec deploy/pi-roam -- pi-roam login --link
```

Replace `http://127.0.0.1:8799` in the link with `https://roam.vanillax.me`, then open it.
The pod log also prints a link at each start, so anyone who can read the log can sign in until it is used or expires.

## Security

- Pi Roam has no sandbox. An agent can read everything in `/data`, including saved provider logins and Pi Roam's own secrets key.
- The pod runs as uid 1000 with no capabilities, a read-only root filesystem and no service account token.
- It reaches Bifrost, DNS and public HTTPS. It cannot reach the LAN, the API server or other apps.
- Public HTTPS is open, so an agent can still send `/data` content out. Give it only narrow Git tokens.

## Updates

The image is a community build, [javierarrieta/pi-roam-image](https://github.com/javierarrieta/pi-roam-image), pinned by digest.
Renovate never automerges it. Take a kopiur snapshot before each bump: a newer release may change the data format.
