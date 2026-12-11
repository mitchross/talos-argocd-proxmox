# Immich: self-hosted photos

Photo and video library. The originals live on the TrueNAS archive and are
mounted read-only as an Immich **external library**. Immich never writes to
them. It owns only thumbnails, transcodes, ML embeddings and database rows.

## Architecture

```
 User → https://photos.vanillax.me (gateway-internal-technitium, LAN only)
       │
       ▼
 immich-server ──────── reads /mnt/photos (read-only NFS, the originals)
       │                writes /library   (NFS on the NAS: uploads, thumbnails, transcodes)
       │
       ├── immich-postgres ── plain Postgres Deployment, Longhorn PVC
       ├── immich-valkey ──── cache, ephemeral
       └── immich-machine-learning ── CLIP + face recognition
                                      runs on the Intel iGPU via OpenVINO
```

The server and ML pods run on **different nodes**. ML is pinned to the node
holding the passed-through Intel iGPU. The server stays where the CPU is. They
talk over the ClusterIP Service. ML receives image bytes in the HTTP request
and never touches the media filesystem.

> **Do not mount `library` or `nfs-photos` into the ML pod.** Upstream gives
> machine-learning only `model-cache:/cache`. Adding the RWO `library` PVC back
> would Multi-Attach the moment the two pods land on different nodes.

## Storage

| Data | Where | Backup |
|---|---|---|
| Originals (~1.3 TB) | TrueNAS NFS, read-only static PV | NAS-side ZFS + replication; `backup-exempt` |
| Phone uploads, thumbnails, previews, transcodes, DB dumps | `library-nas` PVC, 200Gi `truenas-nfs` (NAS) | kopiur **daily** 03:37, read in place (`copyMethod: Direct`) |
| Database | `immich-postgres-data` PVC, 20Gi Longhorn | kopiur **hourly** :23, CHECKPOINT before-hook |
| ML models | `immich-ml-cache-rwx` PVC, 20Gi Longhorn RWX | `backup-exempt`; re-downloads on demand |

Postgres has **two independent backups**. kopiur snapshots the PVC hourly, and
Immich writes its own SQL dump to `/library/backups` at 02:00. The daily
`library` backup then ships that dump at 03:37. Keep that ordering. The dump must be
written before the volume that carries it is snapshotted. The snapshot restores
fast but reproduces any corruption it captured. The dump is the escape hatch.

`library-nas` and `immich-postgres-data` use kopiur restore-before-bind. On recreate they sit `Pending` until
the populator hydrates them, then bind with data. If the repo is unreachable
they stay `Pending` rather than binding empty.

### Why the library is on the NAS

`/library` is read far more than it is written: thumbnails are made once and then
shown thousands of times. The NAS serves those reads from its RAM cache. The
folder no longer takes space on a node SSD or needs a full-volume Longhorn clone
for every backup. The trade-off is slower file creation (about 50 new files a
second over NFS), so a big import or a "regenerate all thumbnails" job runs slower.

`upload/` holds **originals from the phone app**. They exist only here and in the
backups, which is why this volume stays backed up. The Postgres database stays on
Longhorn, because databases wait on every disk write and NFS makes each write slow.

### The NFS mount (originals)

Static PV `nfs-immich-photos`, defined in
`infrastructure/storage/csi-driver-nfs/storage-class.yaml`:

- Server and share: `192.168.10.133:/mnt/BigTank/photos/All`
- In-pod path: `/mnt/photos`, read-only, `nfsvers=4.1 nconnect=16`

It is static rather than dynamic because dynamic NFS CSI provisions a *new*
subdirectory per PVC, and this mounts data that already exists. Use the CSI
driver, never the legacy `nfs:` block, which silently ignores `mountOptions`.

The export maps all clients to `k8-smb-user:nas-private` and is read-only on the
NAS side. Without that mapping the NAS squashes the pod's root to `nobody`, and the
dataset's `2770` mode denies it. The Immich UI then shows
*"Invalid import path: Lacking read permission for folder"*.

## Database

Plain Postgres Deployment in `postgres/`, pinned image, database declared in
env. No operator, no recovery script, no manual sync gate. Recovery is the same
kopiur restore every other PVC gets.

The image is upstream `ghcr.io/immich-app/postgres`. Immich updates the
VectorChord extension itself on start.

### Collation mismatch

Text sort order comes from the image's glibc. When an image change moves glibc,
the server's `wait-for-db` init container holds Immich until Postgres runs the
new image and you rebuild the indexes. Run this in the Postgres pod. It stops
at the first error, so a failed reindex never marks the collation as fixed:

```sh
kubectl -n immich exec deploy/immich-postgres-19 -- sh -ec '
  for db in immich postgres template1; do
    psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d $db -c "REINDEX DATABASE $db"
    psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d $db -c "ALTER DATABASE $db REFRESH COLLATION VERSION"
  done'
```

## Adding the external library

Immich does not create one for you.

1. **Administration > External Libraries > Create Library**, import path
   `/mnt/photos`
2. Set exclusion patterns for NAS and sync artifacts: `**/@eaDir/**`,
   `**/*recycle/**`, `**/*snapshot/**`, `**/.stversions/**`, `**/.stfolder/**`
3. **Settings > External Library:** library watching **off**, periodic scan
   **on**. inotify does not work over NFS, so polling is the only option.
4. Scan.

Leave the **storage template disabled**. It only reorganises files Immich owns.
It never touches external-library files, and the mount is read-only regardless.

## Gotchas

- **Immich tracks assets by path, not content hash.** Renaming a folder on the
  NAS reads as "all deleted, all new" and loses albums, favourites and face
  assignments. Move within the Immich UI, or accept a full re-scan.
- **Deletes in the UI never reach the NAS.** The mount is read-only. To delete
  a file, delete it on the NAS and re-scan.
- **An empty `library` volume fails Immich's integrity check** once the database
  holds asset rows. Immich checks for `.immich` marker files rather than
  re-initialising. The init container seeds them idempotently, which makes a
  cold DR restore work. Do not remove it.
- **`immich-server` uses `Recreate`.** Only one server may run at a time; two
  would run background jobs against the same library.
- **Deleting the namespace does not delete your photos**, but it does delete the
  thumbnails and the database, including albums, tags and faces.

## Recovery

Originals survive anything short of losing the NAS. `immich-postgres-data` and
`library-nas` restore from kopiur automatically on a rebuild. That brings back albums,
faces and the thumbnail working set. See `docs/disaster-recovery.md`.
