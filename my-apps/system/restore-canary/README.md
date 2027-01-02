# restore-canary

Continuous backup health plus an isolated target for proving that the
kopiur restore-before-bind path still works. A daily snapshot and weekly
quick verification run automatically. A monthly Hermes cron job runs the
destructive, byte-for-byte restore drill with
`my-apps/ai/hermes/cron/restore-canary-drill.py`, scoped to namespace
`restore-canary` only; run the same script by hand to drill now. The daily
snapshot alone is not continuous restore proof.

- **Drill.** Write and hash a sentinel. Force or wait for a successful snapshot.
  Delete the `restore-canary-data` PVC **and the `restore-canary-data-restore`
  Restore CR**. Let Argo recreate both. Then verify the restored sentinel
  byte-for-byte. Record the result using the namespace annotations documented in
  the DR runbook. The drill script does all of this and records a fail with
  its reason on any error; Hermes's `alertmanager-watch` opens a Kanban card
  when the last drill failed or is older than 35 days.
- **Deleting the Restore CR is mandatory, not optional.** A `Restore` resolves
  its source **once, at admission, and never re-resolves**. `offset: 0` means
  "latest as of admission", not "latest now". If you delete only the PVC, the
  populator re-hydrates from whatever snapshot the Restore pinned the first time
  it ran. The drill then replays a frozen snapshot and passes no matter how
  broken (or healthy) backups actually are. This silently invalidated every
  drill between 2026-08-03 and 2026-08-13, which restored a 2026-06-10 sentinel
  while reporting `RestoreSucceeded`.
- **Gate the verdict on the pin, not just the bytes.** Before trusting a PASS,
  confirm the Restore re-resolved to the snapshot you just took:
  `kubectl -n restore-canary get restore restore-canary-data-restore \
  -o jsonpath='{.status.resolved.pinnedAt} {.status.resolved.kopiaSnapshotID}'`
  A `pinnedAt` older than the drill snapshot means the result is meaningless.
  A healthy drill goes `Pending -> Restoring -> Bound`. A PVC that binds
  instantly never ran the populator.
- **Full documentation.** `docs/disaster-recovery.md` (what it proves, what it
  does not, bootstrap procedure, failure interpretation, cleanup).
- **Hard rule.** Destructive actions are scoped to namespace `restore-canary`
  and PVC `restore-canary-data` only. Nothing here touches production PVCs.

## Verify batch 00 on Miroir

The [separate check](miroir-check.yaml) restores the January 2, 2027 scheduled Kopiur backup from RustFS.
It requests 1 GiB on each HP. The original Longhorn claim, backup schedule and monthly drill keep running.
The reader mounts only `miroir-check`, read-only. It has no Kubernetes API token.

1. Wait for [the storage withdrawal check](https://github.com/mitchross/talos-argocd-proxmox/pull/4724) to pass and Gen12 to rejoin with both copies current.
   Before merge, confirm `restore-canary-data-daily-20270102034300` still reports 329 bytes and has a Kopia ID.
   Stop if the backup expired. Select and verify a new backup in a reviewed change.
2. After owner merge, wait for a full Argo CD sync. A selective sync skips the reader Job.
   Kopiur must populate the new claim before the reader starts. Missing data must fail the check.
3. From the repository root, use the cluster context with read access and `jq`.

   ```sh
   sh my-apps/system/restore-canary/scripts/verify-miroir.sh
   ```

4. Expect two current HP replicas and four `OK` lines.
   The [verification script](scripts/verify-miroir.sh) compares the backup ID and the restored claim UID with the values Kopiur recorded.
   The Job checks [the original hashes](files.sha256), owner 568, group 568 and mode 0664.
   A later full sync can rerun the reader on the same restored claim. That does not prove a fresh restore.
5. On failure, leave both claims intact. Inspect `kubectl -n restore-canary get restore,pvc,job,events`.
   Keep the Longhorn source. Review cleanup separately before removing the check.
   This exercise does not authorize [cutover](../../../docs/domains/storage/miroir-migration.md).
