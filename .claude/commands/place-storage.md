Decide where the data for `$ARGUMENTS` should live, and how big its PVC should be.

Read `docs/domains/storage/disk-map.md` first. It lists every physical disk, what it
holds, and the placement table this command applies.

## 1. Classify the data

Answer from the app's docs or source, not from its name:

- **Database?** (Postgres, MySQL, SQLite, Redis with persistence) → `longhorn`
  (two copies on different wired nodes). Never NFS.
- **Heavy writer?** (ClickHouse, Kafka, tile renderers, anything writing
  GBs per hour) → `longhorn-flash`, the only enterprise drive.
- **Bulk, read-mostly files the app creates?** (photo libraries, downloads,
  archives) → `truenas-nfs`, `ReadWriteMany`. It creates only ~50 files/s, so not
  for constant small-file churn.
- **Existing files already on the NAS?** → a static NFS/SMB PV
  (`infrastructure/storage/csi-driver-nfs/storage-class.yaml`).
- **A cache that rebuilds itself?** → `longhorn-scratch` as a generic ephemeral
  volume (`spec.volumes[].ephemeral.volumeClaimTemplate`), not a standalone PVC. It
  keeps one copy and is made fresh with each pod, so the cache starts empty after
  every pod restart. Label the template `backup-exempt` with the fully-qualified
  `storage.vanillax.dev/backup-exempt-reason` annotation. A cache that must survive
  restarts goes on `longhorn`, small, with the same backup-exempt labels.
- **Docker/overlay storage or an embedded search engine?** → a Longhorn class
  (`longhorn-scratch` when it is only a cache, like a DinD layer cache). They
  don't work reliably on NFS.

## 2. Size it

Request what the app really uses plus headroom (for example 2× current use), not
"big to be safe". Longhorn books the full request on a disk; oversized volumes
fill the backup-clone disk on paper and hang backups. Check real use with
`kubectl -n <ns> exec <pod> -- df -h <mount>`.

Check registry logs and free space when uploads fail with `invalid content range`.

Before expanding a bound PVC, check that the Argo CD apply mode preserves the live `volumeName`.

A bound PVC cannot shrink. To shrink one that rebuilds itself, **rename** it in
git (for example `photon-data` → `photon-index`): ArgoCD creates the new PVC and
prunes the old one.

## 3. Backups

- `longhorn*` classes: the normal kopiur stub (`.claude/commands/add-backup.md`).
- `truenas-nfs`: the same stub plus a kustomization patch setting
  `copyMethod: Direct` and removing `volumeSnapshotClassName`/`staging`
  (reference: `my-apps/media/immich/kustomization.yaml`). Give the mover no
  `fsGroup`: the NAS maps every client to root, and `fsGroup` would re-chown every
  file on each run.
- **Moving a backed-up volume to a new PVC name?** Point the existing policy at the
  new PVC and set `sourcePathOverride: /pvc/<old-name>` on that source. kopiur
  otherwise records a new path, rejects the change, and would start a second
  backup history (reference: `my-apps/media/immich/kopiur/library.yaml`).

## 4. Report

Tell the user which class, size and backup mode you chose, and why, in one short
paragraph. If the data does not fit any row, ask instead of guessing.
