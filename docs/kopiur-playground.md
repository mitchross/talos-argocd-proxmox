# The kopiur playground

Try a restore in your browser. You can disconnect the simulated backup server and watch the app wait.
The controls only change this page. [Learn how recovery works](learn/course.md) before you try it.

A persistent volume claim (PVC) asks for storage. When you recreate a protected claim, the result depends on the backup lookup.

| State of the Kopia repository | What the PVC does |
|---|---|
| Reachable, and a snapshot exists | It restores the snapshot, then binds with data. |
| Reachable, and no snapshot exists | It binds empty. |
| Unreachable | It stays `Pending` until the backend returns. It never binds empty. |

Enable JavaScript to try the controls. The table summarizes the three outcomes without JavaScript.

<div id="kopiur-playground"></div>

## Five experiments to run

1. Day zero. Click `Sync app from Git` with an empty repository. The PVC binds
   empty, and backups start from there (`onMissingSnapshot: Continue`). Then click
   `Run backup now` and note the file count.
2. Restore on recreate. With a snapshot in the repository, click `Delete the PVC`.
   The PVC goes `Pending` and then binds with data. You do nothing by hand.
3. Repository outage. Click `Take S3 offline`, then `Delete the PVC`. The PVC
   stays `Pending`, retries, and does not bind empty. Bring S3 back and watch the
   restore finish.
4. The missing `dataSourceRef`. Clear the `dataSourceRef` box in the Git panel,
   then click `Delete the PVC`. **The PVC is recreated empty, although the
   snapshots still exist.** Without a `dataSourceRef`, there is no restore.
5. The full rebuild. Select `dataSourceRef` again. Click `Rebuild the cluster`. Git and the repository survive,
   the sync waves run in order, and the app comes back with its data. This is the
   rebuild that [the easy guide](easy-guide.md#the-short-version) describes.

One more experiment: back up an empty volume, then restore it. The restore gives
you the empty volume, because the backup of a fresh instance can replace the
backup of your real data. For that reason, the preflight checklist in
[disaster recovery](disaster-recovery.md) tells you to verify snapshots first.

## What the simulation matches

- The Kubernetes volume populator contract. When a PVC has a `dataSourceRef`, it
  does not bind until the populator finishes.
- The kopiur setting `onMissingSnapshot: Continue`, which means deploy or restore.
  kopiur checks for a backend error before it makes that decision, so it never
  binds empty when the repository is unreachable.
- The backup steps. kopiur takes a CSI snapshot first, and then a mover Job runs.
  When the repository is unreachable, the Job fails and retries, and it writes
  nothing.
- Argo CD recreates objects from Git. [Root waves](domains/argocd/argocd.md#current-wave-ordering) order direct children. Generated apps sync independently.

## What the simulation leaves out

This example assumes a fresh `Restore` on each attempt. A real `Restore` can retain its first backup selection.
See [how to check the selected backup](disaster-recovery.md#check-the-pin-before-the-bytes).

The simulation does not model real timings, Longhorn attach and detach states, or
apps with more than one PVC. It also does not model mover permission failures.
[Mover permissions](domains/storage/kopiur-mover-permissions.md) covers those.

## Where the idea came from

[Webernetes](https://github.com/ngrok/webernetes) from ngrok inspired this page.
Webernetes is a Kubernetes written in TypeScript that runs in your browser. It
models pods and Deployments but has no volumes, and this page is about volumes.
