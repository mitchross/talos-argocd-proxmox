# Imagery: self-hosted satellite tiles at maps.vanillax.me/imagery

A caching proxy for public-domain USGS aerial imagery. It gives the home stack a satellite basemap
with no API key. No client ever contacts a third party: phones ask `maps.vanillax.me`, and this pod
fetches each tile from USGS once and then serves it from disk.

## What runs

- **Source:** the USGS National Map orthoimagery tile service
  (`basemap.nationalmap.gov/.../USGSImageryOnly`). US federal data is public domain; attribution
  is "USDA, USGS The National Map: Orthoimagery". Detail is street-level (zoom 16) across the US.
  Canada and Mexico get the service's lower-detail regional imagery.
- **Server:** the Radar NG tile server (`imagery-rust`, `radar api` with `DISABLE_WORKFLOW_ROUTES=1`)
  in `rust-candidate.yaml`. The HTTPRoute rewrites `/imagery` to its `/basemap/imagery` route.
- **Cache:** 20 Gi Longhorn PVC `imagery-rust-tiles`, capped at 18 GiB by `IMAGERY_DISK_MAX_BYTES`.
  It is backup-exempt because it refills from the source. The old nginx PVC `imagery-tiles` is
  unused and stays until its deletion is approved.
- **URL:** `https://maps.vanillax.me/imagery/{z}/{x}/{y}.jpg` (XYZ, zoom 0–16). The style that uses
  it is `https://maps.vanillax.me/styles/satellite.json`, served by `../versatiles`' map-styles
  nginx.

While USGS is unreachable, the tile server serves the stale cached copy (radar-ng#375). Once someone has viewed an area, the basemap keeps working through upstream outages.

## Check it

```bash
curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' https://maps.vanillax.me/imagery/12/1073/1506.jpg   # fast on the second call
curl -s https://maps.vanillax.me/styles/satellite.json | head -c 80
```

Zoom levels above 16 return 404 on purpose.

## Rollback

To return to nginx, revert the cutover PR; the `imagery-tiles` PVC still holds its cache.
To remove imagery entirely:

Delete this directory and `styles/satellite.json` from `../versatiles`, then sync. Radar NG falls
back to its bundled satellite style.
