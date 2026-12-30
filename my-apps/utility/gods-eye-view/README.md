# God's Eye View

A 3D globe with live public data (flights, satellites, cameras), at <https://gods-eye-view.vanillax.me> on the internal gateway only.
It runs an unmodified [upstream](https://github.com/bilawalsidhu/gods-eye-view) release, built in [homelab-images](https://github.com/mitchross/homelab-images/tree/main/images/gods-eye-view). It is not a fork.

- **No login.** Do not move it to the public gateway without a login in front.
- **No keys.** Google 3D tiles, voice, ships and fires need provider keys. Add them through an ExternalSecret.
- **News and Provider Settings stay off.** Upstream refuses them behind any proxy. Do not strip the forwarding headers: they also protect paid keys.
- **Nothing to back up.** Caches live in `emptyDir`. The browser draws the globe, so the pod needs no GPU.
