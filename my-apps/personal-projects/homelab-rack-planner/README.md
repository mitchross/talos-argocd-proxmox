# Homelab Rack Planner

Plans a 10-inch rack in the browser. Public at https://homelab.vanillax.me (GET only, through Cloudflare); the LAN route also works.

Source: https://gitea.vanillax.me/vanillax/homelab-rack-planner. Every push to its `main` builds `registry.vanillax.me/homelab-rack-planner:vX.Y.Z`. Renovate opens the bump PR here.

Static files only, served by static-web-server (Rust), so there is no storage, secret or backup. The HTTPRoutes send `/ds/api/listings` to deal-scout (operator view on the LAN, public view on the internet) and the LAN route also sends `POST /ds/api/parts/plan` (`ReferenceGrant` in `deal-scout/`). The public route allows only `/`, `/index.html` and `/assets`. Add a rule there if the site gains another public path.

The image holds two builds, and each pod runs one container for each. `web` (port 8080) hides LAN addresses and has no `/private`. `web-lan` (port 8081) has the real values. Only the LAN route uses port 8081. Never point the public route at it.

The Apps page replaced the two Homepage dashboards, now in `my-apps/utility/_archive/`. `apps.vanillax.me` and `homepage.vanillax.me` redirect here.
